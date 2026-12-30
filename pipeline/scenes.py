"""Scene planning: split the script into scenes, each with a visual subject and a preferred source.
Then fetch one image/clip per scene so what is on screen matches what is being said.

Visual sources, most relevant first:
  0. the named public figure's own portrait (lead photo of their Wikipedia article)  -> the person the story is about
  1. photos used in the English Wikipedia article for the named subject (wiki_title)   -> highly specific
  2. Openverse (Flickr and other CC photo collections) search for the subject           -> real photos, wide choice
  3. Wikimedia Commons full-text search for the subject                                -> specific
  4. Pixabay photo / video for the generic English query                               -> generic b-roll
All free-licence (PD / CC0 / CC BY / CC BY-SA), credited in the caption.

Dec 20: a picture shown in one of the last RECENT_REELS Reels is not shown again (media keys in posted.json).
Before this, the Kathmandu article's lead photo was in 17 of the last 30 Reels.
"""
import hashlib
import json
import random
import re
from pathlib import Path

import requests

from . import config, llm, visuals

COMMONS = "https://commons.wikimedia.org/w/api.php"
OPENVERSE = "https://api.openverse.org/v1/images/"
WIKI = "https://en.wikipedia.org/w/api.php"
UA = {"User-Agent": "NepalCanvasBot/1.0 (https://facebook.com/nepalcanvasofficial; nepalcanvas22@gmail.com)"}
BAD = re.compile(r"\.(svg|gif|tif|tiff|pdf|djvu|ogv|webm|png)$|map|flag|logo|coat of arms|seal|emblem|diagram|chart|icon|"
                 r"signature|stamp|banner|collage|locator|wordmark|screenshot", re.I)
LICENSE_OK = re.compile(r"public domain|cc0|cc[ -]by(?!-nc)(?!-nd)", re.I)
MIN_W = 1000
PORTRAIT_MIN_W = 400   # Wikipedia portraits are often small; the person matters more than the resolution
RECENT_REELS = 60      # ~7-10 days of Reels (6 a day until Dec 30, 8 since)
# Too broad to show anything about a story: these articles' photos were the same few in most Reels.
GENERIC_WIKI = {"kathmandu", "nepal", "kathmandu valley", "flag of nepal", "economy of nepal", "politics of nepal",
                "government of nepal", "federal democratic republic of nepal"}
# Neutral Nepal footage when every candidate for a scene is rejected (was always "Kathmandu city aerial").
NEUTRAL = ["Kathmandu city aerial", "Nepal hills village", "Himalaya mountains aerial", "Nepal terraced fields",
           "Kathmandu street traffic", "Nepal river valley", "Bhaktapur street", "Nepal flag waving",
           "Pokhara lake", "Nepal mountain road"]
# A story about an arrest, allegation, crime or court case never gets a portrait: a face beside an accusation
# can read as guilt.
NO_PORTRAIT = re.compile(r"पक्राउ|आरोप|अभियोग|मुद्दा|ठगी|हत्या|बलात्कार|घुस|भ्रष्टाचार|कसुर|हिरासत|फरार|"
                         r"अदालत|कारागार|जेल|अनुसन्धान|छानबिन|arrest|accus|alleg|charge|court|custody|fraud|"
                         r"bribe|corrupt|murder|rape|probe|investigat", re.I)
PATH_KEY = {}   # downloaded file -> media key of its source URL (main.py stores the keys of what was shown)


def media_key(url: str) -> str:
    """Short stable id of a picture/clip URL (query string ignored), stored in posted.json."""
    return hashlib.sha1(url.split("?")[0].encode()).hexdigest()[:12]


def recent_keys(posted: list, n: int = RECENT_REELS) -> set:
    keys = set()
    for p in posted[-n:]:
        keys.update(k for k in (p.get("media") or []) if isinstance(k, str))
    return keys


def portrait_ok(headline: str, text: str) -> bool:
    return not NO_PORTRAIT.search(f"{headline} {text}")

def plan(script: str, headline: str, category: str) -> list[dict]:
    res = llm.ask_json(config.prompt("scenes"),
                       json.dumps({"headline": headline, "category": category, "script": script}, ensure_ascii=False),
                       temperature=0.3)
    if isinstance(res, list):
        res = {"scenes": res}
    out = []
    for s in res.get("scenes", [])[:7]:
        if not s.get("text"):
            continue
        out.append({"text": s["text"], "subject": s.get("subject", ""), "wiki_title": s.get("wiki_title", ""),
                    "person_wiki": s.get("person_wiki", "") if isinstance(s.get("person_wiki"), str) else "",
                    "query_en": s.get("query_en", ""), "source": s.get("source", "stock"), "card": s.get("card", ""),
                    "map": s.get("map", ""), "map_ne": s.get("map_ne", ""), "video_query": s.get("video_query", ""),
                    "number": s.get("number") if isinstance(s.get("number"), dict) else None,
                    "keyword": s.get("keyword", "") if isinstance(s.get("keyword"), str) else "",
                    "quote": s.get("quote") if isinstance(s.get("quote"), dict) else None})
    return out


PERSON = re.compile(r"(?i)\b(people|portraits?|politicians?|births|deaths|men|women|persons?|speeches|speakers|"
                    r"ministers?|members of|leaders?|actors?|actresses|singers?|players?|cricketers?|judges?|"
                    r"officials?|activists?|journalists?|presidents?|chairm[ae]n|crowds?|faces?|selfies?|families)\b")


def _imageinfo(titles: list[str], n: int, people_ok: bool = False, min_w: int = MIN_W):
    """Commons imageinfo for File: titles -> [(image, url, 5, credit)] filtered by size + licence.
    people_ok: only for the named person's own portrait (portrait())."""
    if not titles:
        return []
    try:
        r = requests.get(COMMONS, headers=UA, timeout=20, params={
            "action": "query", "format": "json", "titles": "|".join(titles[:20]), "prop": "imageinfo|categories",
            "cllimit": "max", "iiprop": "url|extmetadata|size", "iiurlwidth": 1600,
            "iiextmetadatafilter": "LicenseShortName|Artist|ImageDescription"})
        pages = list(r.json().get("query", {}).get("pages", {}).values())
    except Exception as e:
        print(f"[commons] {e}"); return []
    out = []
    for p in pages:
        title = p.get("title", "")
        if BAD.search(title):
            continue
        ii = (p.get("imageinfo") or [{}])[0]
        cats = " ".join(c.get("title", "") for c in p.get("categories", []))
        desc = re.sub(r"<[^>]+>", " ", ii.get("extmetadata", {}).get("ImageDescription", {}).get("value") or "")
        if not people_ok and (PERSON.search(cats) or PERSON.search(desc[:300])):
            continue  # no other real person: a wrong face beside a crime/court story is defamation
        if ii.get("width", 0) < min_w or ii.get("height", 0) < min(600, min_w):
            continue
        lic = (ii.get("extmetadata", {}).get("LicenseShortName", {}).get("value") or "")
        if not LICENSE_OK.search(lic):
            continue
        artist = re.sub(r"<[^>]+>", "", ii.get("extmetadata", {}).get("Artist", {}).get("value") or "").strip()[:60]
        name = artist if artist and not re.fullmatch(r"(?i)(myself|own work|self|unknown.*)", artist) \
            else re.sub(r"\.\w+$", "", title[5:])
        out.append(("image", ii.get("thumburl") or ii.get("url"), 5, f"{name} ({lic}, Wikimedia Commons)"))
        if len(out) >= n:
            break
    return out


def wikipedia(title: str, n: int = 3, people_ok: bool = False):
    """Photos actually used in the English Wikipedia article about the subject, in random order (Dec 20: it was
    always the lead photo first, so the same article gave every Reel the same picture)."""
    if not title or title.strip().lower() in GENERIC_WIKI:
        return []
    try:
        r = requests.get(WIKI, headers=UA, timeout=20, params={
            "action": "query", "format": "json", "redirects": 1, "titles": title,
            "prop": "pageimages|images", "piprop": "name", "imlimit": 40})
        pages = list(r.json().get("query", {}).get("pages", {}).values())
    except Exception as e:
        print(f"[wiki] {e}"); return []
    if not pages or "missing" in pages[0]:
        return []
    p = pages[0]
    titles = []
    lead = p.get("pageimage")
    if lead:
        titles.append("File:" + lead)
    for im in p.get("images", []):
        t = im.get("title", "")
        if t not in titles and re.search(r"\.jpe?g$", t, re.I) and not BAD.search(t):
            titles.append(t)
    random.shuffle(titles)
    res = _imageinfo(titles, n, people_ok=people_ok)
    if res:
        print(f"[wiki] {title}: {len(res)} photos")
    return res


def portrait(title: str):
    """The lead photo of a public figure's own Wikipedia article: the face is the person the story names."""
    if not title:
        return []
    try:
        r = requests.get(WIKI, headers=UA, timeout=20, params={
            "action": "query", "format": "json", "redirects": 1, "titles": title, "prop": "pageimages",
            "piprop": "name"})
        pages = list(r.json().get("query", {}).get("pages", {}).values())
    except Exception as e:
        print(f"[portrait] {e}"); return []
    lead = pages[0].get("pageimage") if pages and "missing" not in pages[0] else None
    if not lead or not re.search(r"\.jpe?g$", lead, re.I):
        return []
    res = _imageinfo(["File:" + lead], 1, people_ok=True, min_w=PORTRAIT_MIN_W)
    if res:
        print(f"[portrait] {title}")
    return res


def openverse(query: str, n: int = 6):
    """Openverse search (Flickr and other CC collections): real photos, commercial-use licences only."""
    if not query:
        return []
    try:
        r = requests.get(OPENVERSE, headers=UA, timeout=20, params={
            "q": query, "license_type": "commercial", "page_size": 20, "extension": "jpg", "size": "large"})
        if r.status_code != 200:
            print(f"[openverse] {r.status_code} for {query}"); return []
        results = r.json().get("results") or []
    except Exception as e:
        print(f"[openverse] {e}"); return []
    random.shuffle(results)
    out = []
    for it in results:
        lic, url = (it.get("license") or "").lower(), it.get("url") or ""
        if lic not in ("cc0", "pdm", "by", "by-sa") or not url.startswith("https://"):
            continue
        words = " ".join([it.get("title") or ""] + [t.get("name", "") for t in it.get("tags") or [] if isinstance(t, dict)])
        if BAD.search(words) or PERSON.search(words) or (it.get("width") or 0) < MIN_W:
            continue
        name = "Public domain" if lic in ("cc0", "pdm") else f"CC {lic.upper()} {it.get('license_version') or ''}".strip()
        creator = re.sub(r"\s+", " ", it.get("creator") or "unknown").strip()[:60]
        out.append(("image", url, 5, f"{creator} ({name}, {(it.get('provider') or 'Openverse').title()} via Openverse)"))
        if len(out) >= n:
            break
    if out:
        print(f"[openverse] {query}: {len(out)} photos")
    return out


def article_photo(link: str, source: str):
    """The outlet's own photo for the story (og:image). Used only when ARTICLE_PHOTOS=1 (copyright risk: see README)."""
    if not link:
        return []
    try:
        html_ = requests.get(link, headers={"User-Agent": "Mozilla/5.0"}, timeout=20).text[:200_000]
    except Exception as e:
        print(f"[article] {e}"); return []
    m = (re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', html_)
         or re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image', html_))
    url = m.group(1).strip() if m else ""
    if not url.startswith("https://") or BAD.search(url.split("?")[0]):
        return []
    print(f"[article] photo from {source}")
    return [("image", url, 5, source)]


def commons(query: str, n: int = 3):
    try:
        r = requests.get(COMMONS, headers=UA, timeout=20, params={
            "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": 20,
            "gsrsearch": f"filetype:bitmap filemime:image/jpeg {query}"})
        pages = list(r.json().get("query", {}).get("pages", {}).values())
    except Exception as e:
        print(f"[commons] {e}"); return []
    titles = [p["title"] for p in sorted(pages, key=lambda p: p.get("index", 0)) if not BAD.search(p.get("title", ""))]
    random.shuffle(titles)   # Dec 20: top search hits first meant the same photos for the same subject every time
    res = _imageinfo(titles, n)
    if res:
        print(f"[commons] {query}: {len(res)} photos")
    return res


def _stock(q_en: str, kinds=("photos", "videos")):
    cands = []
    for kind in kinds:
        for t, url, dur in visuals.search(q_en, 3, kind):
            cands.append((t, url, dur, "Pixabay"))
        if cands:
            break
    return cands


def _videos(q: str, n: int):
    """Real moving footage (vertical stock video) for a query."""
    if not q:
        return []
    out = [(t, url, dur, "Pixabay") for t, url, dur in visuals.search(q, n + 4, "videos") if t == "video"]
    random.shuffle(out)
    return out


CHECK = """You are the picture editor of a Nepali TV news Reel. These {n} pictures (Picture 0 to Picture {last}) are
candidates for the moment the presenter says:
"{text}"
(story headline: "{headline}"; picture subject wanted: "{subject}")
Judge EACH picture on its own. Reject a picture (ok=false) if ANY of these is true:
- a real person's face is clearly recognisable (close-up or medium shot of a specific person). Distant crowds, hands, backs are fine.{faces_rule}
- it shows fire, riots, burning buildings, blood, weapons or violence, unless the sentence is about exactly that
- a foreign country's flag, landmark or city when the story is about Nepal
- big readable text, words, dates or numbers in the image (e.g. a calendar, a sign) that are not about the story
- a concert, party, nightclub, sports or entertainment scene when the story is not about that
- religious paintings, cartoons, illustrations or memes
- it is plainly unrelated to the sentence, or would mislead a viewer about what happened
Also give relevance 0-10 (10 = shows exactly what the sentence is about).
Return only JSON: {{"pictures": [{{"i": 0, "ok": true|false, "relevance": 0-10, "why": "<5 words>"}}, ...]}} with one entry per picture."""


def _frame(path: Path) -> bytes | None:
    import subprocess
    if path.suffix == ".jpg":
        src = ["-i", str(path)]
    else:
        src = ["-ss", "1.5", "-i", str(path)]
    try:
        return subprocess.run(["ffmpeg", "-v", "error", *src, "-frames:v", "1", "-vf", "scale=384:-2",
                               "-f", "image2", "-c:v", "mjpeg", "-"], capture_output=True, timeout=30).stdout or None
    except Exception:
        return None


_CHECK = {"start": None, "calls": 0, "fails": 0}
CHECK_BUDGET_S = 300   # at most 5 min of picture checks per Reel, so the job never runs out of time
CHECK_MAX_CALLS = 8    # Dec 6: one batched call per scene (5-7 scenes) instead of one call per picture (was up to 20)
CHECK_MAX_FAILS = 3    # Gemini busy/quota: stop checking for this Reel, keep the pictures
MAX_CANDIDATES = 8     # pictures downloaded and judged per scene (Dec 20: 8, was 6; still one Gemini request)
PER_SOURCE = 2         # photos taken from each photo source, so one source cannot fill the whole scene


FACES_RULE = ("\n  EXCEPTION: Picture(s) {nums} come from the Wikipedia article about \"{subject}\": in those, a public "
              "figure (politician, official, player) at a public event or in a formal portrait is fine.")


def check_many(paths: list, scene: dict, headline: str, faces_ok: set | None = None) -> list:
    """Gemini judges all candidate pictures of one scene in ONE request.
    Returns [(ok, relevance)] in the same order. Fails open (all ok, relevance 5) on error or over budget.
    faces_ok: positions in `paths` whose public-figure faces are allowed (photos of the subject's own article)."""
    import time
    keep_all = [(True, 5)] * len(paths)
    if not paths or not config.GEMINI_API_KEY:
        return keep_all
    st = _CHECK
    st["start"] = st["start"] or time.time()
    if (time.time() - st["start"] > CHECK_BUDGET_S or st["calls"] >= CHECK_MAX_CALLS
            or st["fails"] >= CHECK_MAX_FAILS):
        return keep_all
    frames = [_frame(p) for p in paths]
    idx = [i for i, f in enumerate(frames) if f]
    if not idx:
        return keep_all
    st["calls"] += 1
    try:
        nums = [str(k) for k, i in enumerate(idx) if i in (faces_ok or set())]
        faces_rule = FACES_RULE.format(nums=", ".join(nums), subject=scene.get("subject", "")) if nums else ""
        res = llm.ask_images(CHECK.format(n=len(idx), last=len(idx) - 1, text=scene.get("text", "")[:400],
                                          headline=headline[:150], subject=scene.get("subject", ""),
                                          faces_rule=faces_rule),
                             [frames[i] for i in idx])
    except Exception as e:
        st["fails"] += 1
        print(f"[check] skipped: {e}")
        if st["fails"] >= CHECK_MAX_FAILS:
            print("[check] too many errors, picture check off for this Reel")
        return keep_all
    out = list(keep_all)
    for row in (res.get("pictures") or []) if isinstance(res, dict) else []:
        try:
            j = int(row.get("i"))
            ok, rel = bool(row.get("ok", True)), int(row.get("relevance", 5))
        except Exception:
            continue
        if 0 <= j < len(idx):
            out[idx[j]] = (ok, rel)
            print(f"[check] {'ok' if ok else 'rejected'} {paths[idx[j]].name} rel={rel}: {row.get('why', '')}")
    return out


def suitable(path: Path, scene: dict, headline: str) -> bool:
    """Single-picture check (kept for older callers)."""
    return check_many([path], scene, headline)[0][0]


def fetch_for_scene(scene: dict, workdir: Path, idx: int, want: int = 2, used: set | None = None, headline: str = "",
                    extra: list | None = None):
    """Return up to `want` visuals [(kind, path, dur, credit)] for one scene.
    Mix: about half real moving footage (stock video for `video_query`), the rest the most relevant
    photos of the named subject. Scene 0 opens on motion so the first second is not a still.
    Dec 6: candidates are gathered first, then judged together in one Gemini request, best relevance first.
    Dec 20: `used` holds media keys (this Reel and the last RECENT_REELS Reels), so a picture is never repeated;
    the named person's portrait (person_wiki) and `extra` (the article photo) come first and skip the check."""
    used = used if used is not None else set()
    named = scene.get("source") == "commons" or bool(scene.get("wiki_title"))
    subject, q_en = scene.get("subject") or "", scene.get("query_en") or scene.get("subject") or ""
    vq = scene.get("video_query") or q_en
    n_vid = max(1, want // 2) if (named and want > 1) or idx == 0 else want
    if not named:
        n_vid = want
    cap = min(MAX_CANDIDATES, want + 5)

    cands = []   # (kind, path, dur, credit)
    trusted = set()   # paths that skip the picture check (the named person's portrait, the article photo)

    faces = portrait_ok(headline, scene.get("text", ""))   # public figures may appear (not an arrest/crime story)
    from_article = set()   # paths from the subject's own Wikipedia article (their public-figure faces are allowed)

    def grab(items, limit, trust=False, over_cap=False, article=False):
        added = 0
        for kind, url, dur, credit in items:
            if added >= limit or (len(cands) >= cap and not over_cap):
                break
            key = media_key(url)
            if key in used:
                continue
            ext = ".mp4" if kind == "video" else ".jpg"
            p = workdir / f"s{idx}_{len(cands)}{ext}"
            try:
                visuals.download(url, p)
                used.add(key)
                if p.stat().st_size > 20_000:
                    cands.append((kind, p, dur, credit)); added += 1
                    PATH_KEY[str(p)] = key
                    if trust:
                        trusted.add(p)
                    if article:
                        from_article.add(p)
            except Exception as e:
                print(f"[scene {idx}] download failed: {e}")
        return added

    first = []   # trusted pictures, shown first in this scene
    if extra:
        n0 = len(cands); grab(extra, 1, trust=True); first += [c for c in cands[n0:]]
    person = scene.get("person_wiki") or ""
    if person and faces:
        n0 = len(cands); grab(portrait(person), 1, trust=True); first += [c for c in cands[n0:]]

    got_v = grab(_videos(vq, n_vid + 1), n_vid + 1)
    if got_v < n_vid and q_en != vq:
        grab(_videos(q_en, n_vid), n_vid - got_v)
    # Dec 20: up to PER_SOURCE photos from EACH source (was: fill from the first source that had any), so the
    # picture check can choose between Wikipedia, Openverse/Flickr, Commons and stock photos.
    wiki = scene.get("wiki_title") or subject
    # Dec 20: photos of the subject's own article may show its public figures (a party's leaders, a team's
    # players) in a story that is not about an arrest or crime; in the first test every relevant photo
    # (relevance 8-9, "close-up of specific politician") was rejected and generic office footage won.
    sources_ = ([(lambda: wikipedia(wiki, 8, people_ok=faces), faces), (lambda: openverse(subject, 6), False),
                 (lambda: commons(subject, 6), False)]
                if named else [(lambda: openverse(q_en, 6), False), (lambda: _stock(q_en, ("photos",)), False),
                               (lambda: commons(subject, 5), False)])
    for get, article in sources_:
        if len(cands) >= cap:
            break
        grab(get(), PER_SOURCE, article=article)

    to_check = [c for c in cands if c[1] not in trusted]
    verdicts = check_many([c[1] for c in to_check], scene, headline,
                          faces_ok={i for i, c in enumerate(to_check) if c[1] in from_article})
    good = [(c, rel) for c, (ok, rel) in zip(to_check, verdicts) if ok]
    good.sort(key=lambda x: -x[1])   # stable: equal relevance keeps source order
    vids = [c for c, _ in good if c[0] == "video"][:n_vid]
    photos = first + [c for c, _ in good if c[0] != "video"][:max(0, want - len(vids) - len(first))]
    if len(vids) + len(photos) < want:   # fill from whatever passed
        rest = [c for c, _ in good if c not in vids and c not in photos]
        photos += rest[:want - len(vids) - len(photos)]
    if not vids and not photos:  # everything rejected: neutral Nepal footage beats a wrong picture
        before = len(cands)
        for q in random.sample(NEUTRAL, len(NEUTRAL)):   # Dec 20: rotate (was always "Kathmandu city aerial")
            if grab(_videos(q, 3), 1, over_cap=True):   # even when the candidate cap is used up
                break
        vids = cands[before:before + 1]
    # trusted first; named subject: its photo first (relevance), then footage; scene 0 / generic: footage first
    rest_p = [c for c in photos if c not in first]
    got = first + ((rest_p + vids) if (named and idx > 0) else (vids + rest_p))
    print(f"[scene {idx}] {sum(1 for g in got if g[0] == 'video')} video + {sum(1 for g in got if g[0] != 'video')} photo"
          f" from {len(cands)} candidates" + (f" ({len(first)} portrait/article)" if first else ""))
    return got[:want]
