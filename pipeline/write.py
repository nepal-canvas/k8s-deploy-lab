"""Turn one story into a short hook-first script (spoken + on-screen forms), cards and caption."""
import json
import re

import requests

from . import config, llm, sources

# Dec 10: ~27 s Reels were watched for 6-9 s on average, so aim at ~15-18 s in total (about 2 spoken words a second).
# Earlier: Nov 30 38-60 words (~22-28 s), Nov 22 ~25-35 s.
MIN_WORDS, MAX_WORDS = 22, 34
TARGET = 28
MAX_TAGS = 5   # hashtags per caption (Facebook guidance, Dec 2026)
PAGE_TAGS = ["#NepalNews", "#NepalCanvas"]   # always last in every caption
JUNK_TAGS = {"#news", "#viral", "#fyp", "#trending", "#reels", "#foryou", "#breaking"}
DIGIT_OR_LATIN = re.compile(r"[0-9०-९A-Za-z]")


def fetch_article(link: str) -> str:
    """Pull the page text so the script uses the article, not just the RSS snippet."""
    try:
        r = requests.get(link, headers=sources.UA, timeout=20)
        text = sources.TAG.sub(" ", r.text)
        text = " ".join(text.split())
        return text[:6000]
    except Exception:
        return ""


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[।!?])\s+", text.strip()) if s.strip()]


def finish(res: dict) -> dict:
    """Normalise a pack: sentences [{say, show}] + script (spoken) + subtitle lines."""
    sents = [s for s in res.get("sentences") or [] if isinstance(s, dict) and s.get("say", "").strip()]
    if not sents and res.get("script"):
        sents = [{"say": s, "show": s} for s in split_sentences(res["script"])]
    for s in sents:
        s["say"] = s["say"].strip()
        s["show"] = (s.get("show") or s["say"]).strip()
    res["sentences"] = sents
    res["script"] = " ".join(s["say"] for s in sents)
    return res


def _words(res: dict) -> int:
    return len(res.get("script", "").split())


def hashtags(raw) -> list[str]:
    """At most MAX_TAGS hashtags: the model's most specific tags first (they get the Reel found), then the Page's own.
    Dec 12: Facebook says captions with no more than five hashtags perform best (we used 8-9)."""
    page = {t.lower() for t in PAGE_TAGS}
    seen, specific = set(), []
    for h in raw if isinstance(raw, list) else []:
        if not isinstance(h, str):
            continue
        tag = h.replace(" ", "")
        key = tag.lower()
        if tag.startswith("#") and 2 < len(tag) <= 30 and key not in JUNK_TAGS and key not in page and key not in seen:
            seen.add(key)
            specific.append(tag)
    return specific[:MAX_TAGS - len(PAGE_TAGS)] + PAGE_TAGS


def write(story: dict, shorter: bool = False) -> dict:
    article = story.get("article") or (fetch_article(story["link"]) if story.get("link") else "")
    from datetime import datetime
    pub = story.get("published", "")
    payload = {"source": story["source"], "title": story["title"], "category": story["category"],
               "today_nepal": datetime.now(config.NPT).strftime("%Y-%m-%d %A"),
               "published_nepal": datetime.fromisoformat(pub).astimezone(config.NPT).strftime("%Y-%m-%d %H:%M") if pub else "",
               "rss_text": story["text"], "article_text": article or story["text"],
               "trending_hashtags": [t for t in sources.TREND_CONTEXT.get("x_trends_nepal", []) if t.startswith("#")][:15]}
    if shorter:
        payload["instruction"] = "Keep it to 22-26 words in total. Same facts only, hook first."
    res = finish(llm.ask_json(config.prompt("write"), json.dumps(payload, ensure_ascii=False), temperature=0.5))
    w = _words(res)
    if not MIN_WORDS <= w <= MAX_WORDS:  # one rewrite pass towards the target length
        payload["previous_sentences"] = res.get("sentences", [])
        payload["instruction"] = (f"The previous version had {w} words. Rewrite it to 26-30 words in total, "
                                  "same facts only, hook first, same JSON format.")
        res2 = finish(llm.ask_json(config.prompt("write"), json.dumps(payload, ensure_ascii=False), temperature=0.5))
        if abs(_words(res2) - TARGET) < abs(w - TARGET):
            res = res2
    # hard rules regardless of what the model returned
    for s in res["sentences"]:
        if DIGIT_OR_LATIN.search(s["say"]):
            print(f"[write] digits/latin left in spoken text: {s['say'][:60]}")
    res["hashtags"] = hashtags(res.get("hashtags", []))
    res["punch"] = (res.get("punch") or "").strip()[:26]
    res["cards"] = [c[:60] for c in res.get("cards", [])][:4]
    res["headline"] = res.get("headline", story["title"])[:60]
    res["source"] = story["source"]
    print(f"[write] {_words(res)} words, {len(res['sentences'])} sentences")
    return res
