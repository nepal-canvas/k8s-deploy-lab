"""Which Facebook Page token a run uses. Tokens live in GitHub Secrets only.

Every workflow passes both secrets: FB_PAGE_TOKEN (the old, working token) and FB_PAGE_TOKEN_NEW (a replacement,
usually empty). At the start of a run, FB_PAGE_TOKEN_NEW is used only if it is present AND Meta's debug_token says
it is valid, belongs to our app and Page, and has all four permissions (three to publish Reels, read_insights to read their
insights). In every other case (not set,
invalid, wrong Page, missing permission, or the check itself fails) the run uses FB_PAGE_TOKEN, unchanged.
Rollback: delete the FB_PAGE_TOKEN_NEW secret.

Nothing here refreshes, stores or commits a token, and nothing prints one: the log only says which secret was
used and, if the replacement was skipped, a fixed reason. (The earlier design exchanged the token near expiry
and committed it encrypted as token.enc; that never happened in practice and is removed.)
Expiry and insights permissions are watched by scripts/check_token.py (token-check workflow).
"""
import os

import requests

from . import config

PUBLISH_PERMS = {"pages_show_list", "pages_read_engagement", "pages_manage_posts"}
# Meta's reference also lists pages_manage_engagement for video_insights, but a live test (6 Dec 2026, Graph API Explorer, v26.0) read
# Reel insights without it. It is not required: it would only let the token create, edit and delete Page comments.
INSIGHTS_PERMS = {"read_insights"}
REQUIRED_PERMS = PUBLISH_PERMS | INSIGHTS_PERMS   # the replacement exists to add insights, so it needs all four


def _usable(tok: str, app_id: str, app_secret: str, page_id: str) -> tuple[bool, str]:
    """Ask Meta whether a token can publish to and read insights of our Page. Returns (ok, fixed reason).
    Never raises, never echoes a token."""
    if not (app_id and app_secret):
        return False, "app id or app secret missing, cannot verify it"
    try:
        r = requests.get(f"{config.GRAPH}/debug_token", params={"input_token": tok}, timeout=20,
                         headers={"Authorization": f"Bearer {app_id}|{app_secret}"})
        d = (r.json() or {}).get("data") or {}
    except Exception as e:
        return False, f"could not verify it ({type(e).__name__})"
    if not d.get("is_valid"):
        return False, "Meta says it is not valid"
    if str(d.get("app_id")) != str(app_id):
        return False, "it belongs to a different app"
    if page_id and str(d.get("profile_id")) != str(page_id):
        return False, "it belongs to a different Page"
    missing = REQUIRED_PERMS - set(d.get("scopes") or [])
    if missing:
        return False, "missing " + ", ".join(sorted(missing))
    return True, "valid"


def choose(app_id: str = "", app_secret: str = "") -> str:
    old = os.getenv("FB_PAGE_TOKEN", "") or config.FB_PAGE_TOKEN
    new = os.getenv("FB_PAGE_TOKEN_NEW", "")
    if new:
        ok, why = _usable(new, app_id or os.getenv("FB_APP_ID", ""), app_secret or os.getenv("FB_APP_SECRET", ""),
                          config.FB_PAGE_ID)
        if ok:
            print("[token] using FB_PAGE_TOKEN_NEW (checked: valid, our app and Page, all four permissions)")
            return new
        print(f"[token] FB_PAGE_TOKEN_NEW not used: {why}; using FB_PAGE_TOKEN")
    elif old:
        print("[token] using FB_PAGE_TOKEN")
    return old


def current() -> str:
    return choose()


def refresh_if_needed(app_id: str = "", app_secret: str = "") -> str:
    """Kept so callers do not change. It no longer refreshes anything; it picks the token (see choose)."""
    return choose(app_id, app_secret)
