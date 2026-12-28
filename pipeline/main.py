"""One run = one Reel; state in posted.json.

Exit codes (Dec 2026): 0 = a Reel was published/scheduled, or nothing was due (no story good enough, cap reached,
already done). 1 = something failed (voice, length, render, publish), so GitHub marks the run red and notifies.
A slot that failed before anything reached Facebook is released (a later attempt may retry it); a slot that
failed after the upload finished is kept as FAILED (never retried automatically: no duplicate Reels)."""
import json
import random
import re
import shutil
import subprocess
import time
import smtplib
import sys
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

import os
from . import (config, facebook, infocards, link, motion, render, scenes, schedule, score, sources, token, tts, visuals,
               write)


MAX_VOICE = 83.0  # LEAD + voice + TAIL + OUTRO must stay under 90 s


# Nov 26: every Reel ends by asking the viewer to follow (spoken + end card + caption)
FOLLOW_CTA = {"say": "नेपाल क्यानभास फलो गर्नुहोस्।",   # Dec 10: shortened (was ~3.5 s) to keep Reels ~15-18 s
              "show": "Nepal Canvas फलो गर्नुहोस्"}


def _said(part: str, text: str) -> bool:
    """True when every word of `part` occurs in `text`: on-screen words (keyword, quote) must be words the voice-over
    really says, never something the model made up or attributed."""
    words = re.sub(r"[।॥,.!?;:'\"“”‘’()\[\]{}–—-]", " ", part or "").split()
    return bool(words) and all(w in (text or "") for w in words)


def _info_visuals(sc: dict, i: int, pack: dict, work) -> list:
    """Map, number and quote cards for one scene; animated (motion.py) when config.ANIMATIONS, else still cards.
    Scene 0 gets none of them: it opens on the story's own picture. Animated: at most ONE card per scene (a quote,
    else the number, else the map) so it has time to play, and the keyword pop (sc['keyword_clip']) only in a scene
    without a card, where it lands on the footage instead of on another card's text."""
    info, anim = [], config.ANIMATIONS
    if i == 0:
        return info
    if anim:
        q = sc.get("quote") or {}
        if q.get("text") and q.get("who") and _said(q["text"], sc.get("text", "")):
            if (c := motion.quote_clip(q["text"], q["who"], work / f"quote{i}.mp4")):
                return [("anim", c, 0, None)]
        elif q.get("text"):
            print(f"[main] quote skipped (not in the script): {q['text'][:40]}")
        num = sc.get("number") or {}
        if num.get("value") and any(ch.isdigit() for ch in num["value"]):
            if (n := motion.number_clip(num["value"], num.get("label", ""), work / f"num{i}.mp4")):
                return [("anim", n, 0, None)]
        if sc.get("map"):
            if (m := motion.map_clip(sc["map"], sc.get("map_ne", ""), pack.get("kicker", ""), work / f"map{i}.mp4")):
                return [("anim", m, 0, "geoBoundaries (CC BY 4.0)")]
        kw = sc.get("keyword", "")
        if kw and _said(kw, sc.get("text", "")):
            sc["keyword_clip"] = motion.keyword_overlay(kw, work / f"kw{i}.mov")
        elif kw:
            print(f"[main] keyword skipped (not in the script): {kw}")
        return info
    if sc.get("map"):   # still cards, as before (both may appear)
        if (m := infocards.map_card(sc["map"], sc.get("map_ne", ""), pack.get("kicker", ""), work / f"map{i}.png")):
            info.append(("card", m, 0, "geoBoundaries (CC BY 4.0)"))
    num = sc.get("number") or {}
    if num.get("value") and any(ch.isdigit() for ch in num["value"]):
        if (n := infocards.number_card(num["value"], num.get("label", ""), work / f"num{i}.png")):
            info.append(("card", n, 0, None))
    return info

def posts_last_24h(posted):
    cut = datetime.now(timezone.utc) - timedelta(hours=24)
    return sum(1 for p in posted if p.get("published_at") and datetime.fromisoformat(p["published_at"]) > cut)


def evergreen_item(posted):
    used = {p["id"] for p in posted}
    month = datetime.now(config.NPT).month
    items = [p for p in sorted(config.EVERGREEN.glob("*.json"))
             if month in json.loads(p.read_text(encoding="utf-8")).get("months", range(1, 13))]  # in season only
    fresh = [p for p in items if f"ever-{p.stem}" not in used] or items
    p = random.choice(fresh)
    data = json.loads(p.read_text(encoding="utf-8"))
    data["id"] = f"ever-{p.stem}"
    data["source"] = data.get("source", "Nepal Canvas")
    return data


def alert(subject, body):
    to, pw = os.getenv("ALERT_EMAIL"), os.getenv("GMAIL_APP_PASSWORD")
    if not (to and pw):
        return
    m = EmailMessage(); m["Subject"] = subject; m["From"] = to; m["To"] = to; m.set_content(body)
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
            s.login(to, pw); s.send_message(m)
    except Exception as e:
        print(f"[alert] {e}")


UPLOAD_STARTED = False


class RunFailed(SystemExit):
    """A real failure: alert, release/keep the slot as appropriate, exit 1."""


def fail(subject, body):
    print(f"[main] FAILED: {subject}: {body}")
    alert(f"Nepal Canvas: {subject}", str(body))
    raise RunFailed(1)


def record(posted, slot_key, row):
    """One stable record per slot: the slot's CLAIMED row becomes the published (or failed) row, keeping its
    claim fields (claimed_at, run). Without a claimed slot (manual/draft runs) a new row is appended."""
    claim = next((p for p in posted if slot_key and p.get("slot_key") == slot_key and p.get("state") == "CLAIMED"),
                 None)
    if claim is not None and row.get("slot_key"):
        claim.update(row)
        return claim
    posted.append(row)
    return row


def _release_claim(slot_key):
    """The run ended without uploading anything: let a later attempt try this slot again."""
    if not slot_key or UPLOAD_STARTED:
        return
    try:
        posted = json.loads(config.POSTED.read_text())
        for p in posted:
            if p.get("slot_key") == slot_key and p.get("state") == "CLAIMED":
                p["state"] = "RELEASED"
        config.POSTED.write_text(json.dumps(posted, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"[main] nothing uploaded, slot {slot_key} released")
    except Exception as e:
        print(f"[main] release failed: {e}")


def main():
    try:
        _main()
    finally:
        _release_claim(os.getenv("SLOT_KEY", ""))
        try:
            from . import llm
            print(llm.summary())
        except Exception:
            pass


def _main():
    global UPLOAD_STARTED
    config.FB_PAGE_TOKEN = token.refresh_if_needed(os.getenv('FB_APP_ID', ''), os.getenv('FB_APP_SECRET', ''))
    slot = os.getenv("SLOT_KIND") or config.slot_for_now()
    slot_key, slot_time = os.getenv("SLOT_KEY", ""), os.getenv("SLOT_TIME", "")
    posted = sources.load_posted()
    link_url = os.getenv("LINK", "").strip()
    link_story = None
    if link_url:  # the owner pasted a link: build and publish it now (or at AT=HH:MM Nepal time)
        try:
            link_story = link.story_from_link(link_url)
        except Exception as e:
            print(f"[main] link failed: {e}")
            alert("Nepal Canvas: link could not be read", f"{link_url}\n{e}")
            raise SystemExit(1)
        slot, slot_key = "breaking", f"link-{link_story['id']}"
        at_txt = os.getenv("AT", "").strip()
        if at_txt:
            hh, mm = (int(x) for x in at_txt.split(":"))
            t = datetime.now(config.NPT).replace(hour=hh, minute=mm, second=0, microsecond=0)
            if t < datetime.now(config.NPT):
                t += timedelta(days=1)
            slot_time = t.isoformat()
    print(f"[main] slot={slot} key={slot_key or 'manual'} for={slot_time or 'now'} mode={config.MODE} "
          f"posted24h={posts_last_24h(posted)}")
    if slot_key and any(p.get("slot_key") == slot_key and p.get("state") not in ("CLAIMED", "RELEASED")
                        for p in posted):
        print("[main] slot already done"); return
    cap = 29 if link_url else config.MAX_POSTS_24H  # owner links may use the last slots under Meta's 30
    if config.MODE != "dry" and posts_last_24h(posted) >= cap:
        print("[main] 24h cap reached, skipping"); return

    work = config.OUT / datetime.now(config.NPT).strftime("%Y%m%d-%H%M")
    work.mkdir(parents=True, exist_ok=True)

    breaking = os.getenv("BREAKING") == "1"
    if link_story:
        story = link_story
    elif breaking:
        # extra Reel only for a story many outlets are carrying right now; otherwise post nothing
        cands = sources.candidates()
        # genuinely breaking: carried by 6+ outlets within 2 h (not a feature, not sport/entertainment)
        hot = [c for c in cands if c.get("category") != "india" and c.get("age_h", 99) <= 2
               and c.get("coverage", 0) >= 6]
        print(f"[main] breaking check: {len(hot)} hot stories")
        if not hot:
            return
        config.MIN_SCORE = max(config.MIN_SCORE, 85)
        story = score.pick(hot, "breaking")
        if not story or story.get("category") not in ("breaking", "disaster", "accident", "politics", "weather", "notice"):
            print("[main] no genuinely breaking story right now"); return
    else:
        if slot == "international":   # world stories rarely reach 75; a good one at 65 still beats a skipped slot
            config.MIN_SCORE = min(config.MIN_SCORE, 65)
        try:   # fresh plays for the hit window, so score._hits sees a Reel that took off since the last run or overnight
            from . import analytics
            analytics.update(posted, config.FB_PAGE_TOKEN, hours=score.HIT_HOURS)
        except Exception as e:
            print(f"[main] stats refresh skipped: {e}")
        story = score.pick(sources.candidates(), slot) if config.GEMINI_API_KEY else None
    if story:
        pack = write.write(story)
        pack["id"] = story["id"]; pack["title"] = story["title"]; pack["link"] = story.get("link", "")
        pack["follow_up"] = story.get("follow_up", False)
    elif slot_key and not slot_key.startswith("link-"):
        print("[main] no story scored high enough: slot skipped (no filler)"); return
    else:
        pack = write.finish(evergreen_item(posted))
        print(f"[main] evergreen: {pack['id']}")

    # voice: one take, hard length budget (Reels API max is 90 s)
    voice = work / "voice.mp3"
    t0 = time.time()
    for attempt in range(2):
        if not any(s.get("say") == FOLLOW_CTA["say"] for s in pack["sentences"]):   # last words: ask to follow
            pack["sentences"].append(dict(FOLLOW_CTA))
            pack["script"] = pack["script"].rstrip() + " " + FOLLOW_CTA["say"]
        says = [s["say"] for s in pack["sentences"]]
        try:
            vlen = tts.synth(pack["script"], voice, says)
        except Exception as e:
            fail("TTS failed", e)
        if vlen > MAX_VOICE and vlen <= MAX_VOICE * 1.10:
            fast = work / "voice_fast.mp3"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(voice), "-af",
                            f"atempo={vlen / MAX_VOICE:.3f}", "-b:a", "160k", str(fast)], check=True)
            fast.replace(voice); vlen = tts.duration(voice)
            print(f"[main] voice sped up to {vlen:.1f}s")
        if vlen <= MAX_VOICE:
            break
        if attempt == 0 and story:
            print(f"[main] voice {vlen:.0f}s too long -> shorter rewrite")
            keep = {k: pack[k] for k in ("id", "title", "link")}
            pack = write.write(story, shorter=True); pack.update(keep)
            continue
        fail("script too long", f"{pack['headline']} {vlen:.0f}s voice, over the {MAX_VOICE:.0f}s budget")
    says = [s["say"] for s in pack["sentences"]]
    shows = [s["show"] for s in pack["sentences"]]
    sent_times = tts.sentence_times(voice, says)

    # scene plan: what is on screen while each sentence is spoken
    tpl = random.choice(visuals.TEMPLATES)
    end_card = visuals.card(pack.get("takeaway", ""), work / "c_end.png", tpl, kicker="तपाईंका लागि",
                            small=f"स्रोत: {pack['source']}", follow=True)
    # Dec 20: the scene planner never sees the follow line (it got its own scene and almost always the same
    # Kathmandu photo); it is spoken over the last story scene instead.
    plan_script = " ".join(s["say"] for s in pack["sentences"] if s.get("say") != FOLLOW_CTA["say"])
    try:
        plan = scenes.plan(plan_script, pack["headline"], pack.get("category", "news")) if config.GEMINI_API_KEY else []
    except Exception as e:
        print(f"[main] scene plan failed: {e}"); plan = []
    if plan:
        plan[-1]["text"] = plan[-1]["text"].rstrip() + " " + FOLLOW_CTA["say"]
    if not plan:  # fallback: split sentences evenly over the cards
        cards = pack.get("cards") or [pack["headline"]]
        k = max(len(says) // max(len(cards), 1), 1)
        plan = [{"text": " ".join(says[i*k:(i+1)*k]) or c, "card": c, "subject": "", "query_en": kw, "source": "stock"}
                for i, (c, kw) in enumerate(zip(cards, (pack.get("keywords") or ["Nepal"]) * 4))]
    used, shots = scenes.recent_keys(posted), 0   # never repeat a picture from the last ~10 days of Reels
    art = scenes.article_photo(pack.get("link", ""), pack.get("source", "")) if config.ARTICLE_PHOTOS and story else []
    for i, sc in enumerate(plan):
        print(f"[plan] scene {i}: subject={sc.get('subject', '')!r} wiki={sc.get('wiki_title', '')!r} "
              f"person={sc.get('person_wiki', '')!r} video={sc.get('video_query', '')!r} "
              f"map={sc.get('map', '')!r} number={bool(sc.get('number'))} quote={bool(sc.get('quote'))} "
              f"keyword={sc.get('keyword', '')!r}")
        est = len(sc.get("text", "")) / 14  # ~14 Devanagari chars per second of speech
        info = []
        try:
            info = _info_visuals(sc, i, pack, work)
        except Exception as e:
            print(f"[main] info card failed: {e}")
        want = max(1, min(4, round(est / 3)) - len(info))   # Dec 20: a new picture every ~3 s (was ~4-5 s, repeated)
        sc["visuals"] = info + scenes.fetch_for_scene(sc, work, i, want=want, used=used, headline=pack.get("headline", ""),
                                                      extra=art if i == 0 else None)
        shots += len(sc["visuals"])
    media = list(dict.fromkeys(k for sc in plan for v in sc.get("visuals", [])
                               if (k := scenes.PATH_KEY.get(str(v[1])))))
    print(f"[main] scenes={len(plan)} visuals={shots} new pictures={len(media)} ({time.time() - t0:.0f}s so far)")

    out = work / "reel.mp4"
    t1 = time.time()
    render.build(voice, vlen, says, shows, sent_times, pack["headline"], pack.get("kicker", ""), end_card,
                 plan, work, out, tpl, punch=pack.get("punch", ""), animate=config.ANIMATIONS,
                 mood=render.mood_for((story or {}).get("category") or pack.get("category", "")))
    total = tts.duration(out)
    print(f"[main] rendered {out} total={total:.1f}s voice={vlen:.1f}s render={time.time() - t1:.0f}s")
    credits = [c for c in (work / "credits.txt").read_text(encoding="utf-8").splitlines() if c.strip()]
    photo_line = ("\nतस्बिर: " + "; ".join(credits[:5])) if credits else ""
    caption = f"{pack.get('caption_ne', pack['headline']).strip()}\n\n{pack.get('caption_en', '').strip()}\n\n" \
              f"👉 दिनभरका मुख्य खबर छोटोमा: Nepal Canvas फलो गर्नुहोस्\n\n" \
              f"स्रोत: {pack['source']}{photo_line}\n\n{' '.join(pack['hashtags'])}"
    (work / "caption.txt").write_text(caption, encoding="utf-8")
    print("[main] caption:\n" + caption)
    if total > 89.5:
        fail("video too long", f"{total:.1f}s (Reels API max 90 s)")

    if config.MODE == "dry":
        return
    try:
        state, at = ("DRAFT" if config.MODE == "draft" else "PUBLISHED"), None
        if state == "PUBLISHED" and slot_time:
            at = datetime.fromisoformat(slot_time)
            if (at - datetime.now(timezone.utc)).total_seconds() >= schedule.MIN_LEAD * 60:
                state = "SCHEDULED"
            else:
                at = None
        title_now = pack.get("title", pack["headline"]).strip()
        if any(p.get("title", "").strip() == title_now and p.get("fb_video_id") and p.get("state") != "DELETED"
               for p in posted[-40:]):
            print("[main] this exact story is already on the Page, not posting it again"); return
        UPLOAD_STARTED = True   # from here a Reel may exist on Facebook: never release the slot
        vid = facebook.publish_reel(out, caption, state, int(at.timestamp()) if at else None)
        print(f"[main] {state.lower()} video {vid}" + (f" for {at.isoformat()}" if at else ""))
    except Exception as e:
        phase, vid = getattr(e, "phase", ""), getattr(e, "video_id", None)
        if phase in ("start", "upload"):   # nothing can be visible on the Page yet: the slot may be retried
            UPLOAD_STARTED = False
        else:                              # finish/status/unknown: keep the slot so it is never posted twice
            record(posted, slot_key, {"id": pack["id"], "title": pack.get("title", pack["headline"]),
                                      "fb_video_id": vid, "source": pack.get("source", ""), "slot": slot,
                                      "slot_key": slot_key or None, "state": "FAILED", "fail_phase": phase or "?",
                                      "error": str(e)[:300],
                                      "failed_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
            config.POSTED.write_text(json.dumps(posted, ensure_ascii=False, indent=1), encoding="utf-8")
        fail("publish failed", f"{pack['headline']} (phase {phase or '?'}, video {vid or '-'})\n{e}")
    record(posted, slot_key, {"id": pack["id"], "title": pack.get("title", pack["headline"]), "fb_video_id": vid,
                              "source": pack.get("source", ""), "follow_up": pack.get("follow_up", False),
                              "slot": slot, "slot_key": (slot_key or None) if state != "DRAFT" else None,
                              "media": media,
                              "state": state, "scheduled_for": at.isoformat() if at else None,
                              "published_at": (at or datetime.now(timezone.utc)).isoformat(),
                              "fb_status": dict(facebook.LAST_STATUS)})
    config.POSTED.write_text(json.dumps(posted, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[main] published video {vid} status={facebook.LAST_STATUS}")
    try:
        from . import analytics
        analytics.update(posted, config.FB_PAGE_TOKEN, days=2)   # the full 30-day refresh runs daily in fb-admin
    except Exception as e:
        print(f"[main] stats skipped: {e}")


if __name__ == "__main__":
    main()
