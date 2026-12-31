"""Central settings. Everything tunable lives here or in prompts/."""
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out"
ASSETS = ROOT / "assets"
PROMPTS = ROOT / "prompts"
EVERGREEN = ROOT / "evergreen"
POSTED = ROOT / "posted.json"

NPT = timezone(timedelta(hours=5, minutes=45))

MODE = os.getenv("MODE", "publish")  # publish | draft | dry
BRANCH = os.getenv("GITHUB_REF_NAME", "main") or "main"
if BRANCH != "main" and MODE != "dry":   # test runs on a feature branch never touch the real Page
    print(f"[config] branch '{BRANCH}': MODE forced from {MODE} to dry")
    MODE = "dry"
MIN_SCORE = int(os.getenv("MIN_SCORE", "75"))  # Nov 22: skip a slot rather than post a weak story (aim: 1000+ plays each)
MAX_POSTS_24H = int(os.getenv("MAX_POSTS_24H", "25"))  # Meta cap is 30
MAX_AGE_HOURS = 12  # newest first; widened to 24/36 h only if fewer than 15 Nepal stories
RECENT_DAYS = 7

# One key, one project. Dec 6: the earlier "second key for the morning" idea is dropped: Google's API terms
# (section 2(d)) forbid working around documented limits, and Gemini limits apply per project. Instead each
# run uses fewer calls (batched picture checks, see scenes.py) and prints a call count (llm.summary()).
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODELS = ["gemini-flash-latest", "gemini-flash-lite-latest", "gemini-3.5-flash-lite"]  # fallback order (gemini-2.5-flash is retired: 404)
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "")
PIXABAY_API_KEY = os.getenv("PIXABAY_API_KEY", "")
FB_PAGE_ID = os.getenv("FB_PAGE_ID", "")
FB_PAGE_TOKEN = os.getenv("FB_PAGE_TOKEN", "")
GRAPH_VERSION = os.getenv("GRAPH_VERSION", "v23.0")
GRAPH = f"https://graph.facebook.com/{GRAPH_VERSION}"
RUPLOAD = f"https://rupload.facebook.com/video-upload/{GRAPH_VERSION}"
# Meta: realistic AI video or audio needs an AI label; unlabeled realistic AI content can lose recommendations.
# Our voice-over is AI (Gemini TTS), so Reels self-declare with is_ai_generated (facebook.py). FB_AI_LABEL=0 turns it off.
FB_AI_LABEL = os.getenv("FB_AI_LABEL", "1") == "1"
# The outlet's own photo for the story as the first picture (repo variable ARTICLE_PHOTOS=1). Off by default: news
# photos are the outlet's copyright, so a takedown or a strike on the Page is possible.
ARTICLE_PHOTOS = os.getenv("ARTICLE_PHOTOS", "0") == "1"
# Animated scenes (motion.py): number counters, district map with a dropping pin, quote cards, keyword pops, the
# headline appearing word by word and a story-progress chip. Repository variable ANIMATIONS=1, or the post-reel
# "animations" input for a single test run. Off by default until a sample has been approved.
ANIMATIONS = os.getenv("ANIMATIONS", "0") == "1"

VOICES = ["ne-NP-HemkalaNeural", "ne-NP-SagarNeural"]
FONT = ASSETS / "fonts" / "NotoSansDevanagari.ttf"
FONT_LATIN = ASSETS / "fonts" / "NotoSans.ttf"

# Hashtags: pipeline/write.py (MAX_TAGS, 3 specific tags + #NepalNews #NepalCanvas).

# slot -> categories the scorer prefers, and the fallback kind
SLOTS = {
    "morning":    {"prefer": ["news", "weather"],        "fallback": "evergreen"},
    "politics":   {"prefer": ["politics"],               "fallback": "any"},
    "breaking":   {"prefer": ["breaking", "accident", "disaster"], "fallback": "trending"},
    "publicinfo": {"prefer": ["publicinfo", "notice"],   "fallback": "evergreen"},
    "evening":    {"prefer": ["news", "politics"],       "fallback": "any"},  # real news beats a tips Reel at prime time
    "sports":     {"prefer": ["sports"],                 "fallback": "any"},
    "national":   {"prefer": ["national", "economy", "news"], "fallback": "any"},
    "international": {"prefer": ["international"],       "fallback": "any"},
    "useful":     {"prefer": ["useful", "publicinfo", "economy"], "fallback": "any"},  # a change in daily life (prompts/score.txt)
    "human":      {"prefer": ["human", "national"],      "fallback": "any"},           # real people, a clear outcome
}


def slot_for_now() -> str:
    forced = os.getenv("SLOT", "").strip()
    if forced:
        return forced
    h = datetime.now(NPT).hour
    if h < 9:
        return "morning"
    if h < 12:
        return "politics"
    if h < 15:
        return "breaking"
    if h < 17:
        return "publicinfo"
    return "evening"


def prompt(name: str) -> str:
    return (PROMPTS / f"{name}.txt").read_text(encoding="utf-8")
