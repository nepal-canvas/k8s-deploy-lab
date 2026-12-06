"""Read-only check of the Facebook Page token. It never prints, saves or commits a token.

  python scripts/check_token.py [all|current|new|selection] [--video VIDEO_ID]

  all      checks FB_PAGE_TOKEN and, if saved, FB_PAGE_TOKEN_NEW; the worse result decides the exit code (default)
  current  checks FB_PAGE_TOKEN (the token publishing uses unless a valid replacement is saved)
  new      checks FB_PAGE_TOKEN_NEW (the replacement; it must also have the two insights permissions)
  selection  runs the real choice in pipeline/token.py against Meta for four cases and shows which secret a run
           would use: replacement not set, a made-up invalid value, the old token in its place (valid but missing
           the insights permissions), and the real FB_PAGE_TOKEN_NEW if saved. Read-only; prints secret names only.

Two Graph API reads, nothing else:
  1. GET /debug_token  (app token in the Authorization header): valid?, Page, permissions, expiry dates
  2. GET /{video-id}/video_insights?metric=blue_reels_play_count  (Page token in the Authorization header)
     on one recent Reel from posted.json: does insights work with this token?

Output: a short report in the log and the job summary. Every line passes through a redactor that
removes the token, the app secret and anything shaped like an access token. Network errors are
reported by type only, because a library error message can contain the request URL.
Exit code: 0 = token works for publishing (insights may still be missing),
           1 = token invalid, wrong app or Page, a publishing permission is missing, or it expires within 14 days,
           2 = the check itself could not run (no token, network error, unexpected error).
"""
import io
import json
import time
import os
import re
import sys
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
GRAPH = f"https://graph.facebook.com/{os.getenv('GRAPH_VERSION', 'v23.0')}"

# Each permission and the call in this repo that needs it (Meta's reference, checked 6 Dec 2026).
PUBLISH = {
    "pages_show_list": "POST /{page-id}/video_reels (publish Reels)",
    "pages_read_engagement": "POST /{page-id}/video_reels (publish Reels)",
    "pages_manage_posts": "POST /{page-id}/video_reels (publish Reels)",
}
INSIGHTS = {
    "read_insights": "GET /{video-id}/video_insights (plays, watch time)",
}
# Not needed: this repo publishes only through /{page-id}/video_reels, and the working token has no publish_video.
NOT_NEEDED = {
    "publish_video": "not used (Reels publish via video_reels); today's working token has no publish_video",
    "pages_manage_engagement": "not needed: Reel insights read without it (live test 6 Dec 2026); it allows editing Page comments",
}
WARN_DAYS = 14   # exit 1 when the token expires within this many days, so the daily run alerts in time

_TOKEN_SHAPES = [
    re.compile(r"EAA[A-Za-z0-9]{10,}"),
    re.compile(r"((?:access|input|fb_exchange)_token|client_secret)=[^&\s\"']+"),
    re.compile(r"(Bearer|OAuth)\s+[^\s\"']+", re.I),
    re.compile(r"\b\d{6,}\|[A-Za-z0-9_\-]{8,}"),   # app token: <app id>|<secret>
]


class Redactor:
    def __init__(self, *secrets):
        self.secrets = sorted({s for s in secrets if s and len(s) >= 6}, key=len, reverse=True)

    def __call__(self, text) -> str:
        text = str(text)
        for s in self.secrets:
            text = text.replace(s, "***")
        for rx in _TOKEN_SHAPES:
            text = rx.sub(lambda m: (m.group(1) + "=***") if m.lastindex and "=" in m.group(0) else "***", text)
        return text


def _when(ts):
    if not ts:
        return "never", None
    d = datetime.fromtimestamp(int(ts), timezone.utc)
    days = (d - datetime.now(timezone.utc)).days
    return d.strftime("%Y-%m-%d"), days


# Meta error codes, so a refusal for permissions is never confused with a blip (Graph API error reference).
RATE_LIMIT_CODES = {4, 17, 32, 613, 80001}     # app, user, Page and per-hour call limits
TEMPORARY_CODES = {1, 2}                       # unknown error / service temporarily unavailable
TOKEN_CODES = {102, 190}                       # session or access token invalid
PERMISSION_CODES = {10, 283}                   # plus 200-299: permission errors
RETRY_WAIT = 10                                # seconds before the one retry of a temporary failure


def classify(status, code, err):
    """Kind of a failed Graph call: network, rate_limit, temporary, token, permission or other."""
    if status is None:
        return "network"
    if status == 429 or code in RATE_LIMIT_CODES:
        return "rate_limit"
    if status >= 500 or code in TEMPORARY_CODES or (err or {}).get("is_transient"):
        return "temporary"
    if code in TOKEN_CODES:
        return "token"
    if code in PERMISSION_CODES or (isinstance(code, int) and 200 <= code <= 299):
        return "permission"
    return "other"


def _graph(path, params, token, red):
    """GET a Graph path. Returns (json, None, None, info) or (None, redacted error, kind, info), where info holds
    the HTTP status, Meta error code, subcode and is_transient (never a token). Never raises."""
    info = {"status": None, "code": None, "subcode": None, "is_transient": None}
    try:
        r = requests.get(f"{GRAPH}/{path}", params=params, timeout=30,
                         headers={"Authorization": f"Bearer {token}"})
    except requests.RequestException as e:
        return None, f"network error ({type(e).__name__})", "network", info
    info["status"] = r.status_code
    try:
        body = r.json()
    except ValueError:
        return None, f"HTTP {r.status_code}, not JSON", ("temporary" if r.status_code >= 500 else "other"), info
    if not r.ok or (isinstance(body, dict) and "error" in body):
        err = body.get("error", {}) if isinstance(body, dict) else {}
        info.update(code=err.get("code"), subcode=err.get("error_subcode"), is_transient=err.get("is_transient"))
        msg = str(err.get("message", ""))[:160]
        kind = classify(r.status_code, err.get("code"), err)
        return None, red(f"HTTP {r.status_code}, code {err.get('code')}, subcode {err.get('error_subcode')}: {msg}"), \
            kind, info
    return body, None, None, info


def graph_get(path, params, token, red):
    """GET a Graph path. Returns (json, None) or (None, short redacted error). Never raises."""
    body, err, _, _ = _graph(path, params, token, red)
    return body, err


def recent_reel():
    """Newest Reel in posted.json that should already be live (published time at least 2 h ago)."""
    try:
        rows = json.loads((ROOT / "posted.json").read_text(encoding="utf-8"))
    except Exception:
        return None
    now = datetime.now(timezone.utc)
    best = None
    for p in rows:
        vid, at = p.get("fb_video_id"), p.get("published_at")
        if not vid or p.get("state") in ("DELETED", "FAILED", "DRAFT", "RELEASED"):
            continue
        try:
            t = datetime.fromisoformat(at)
        except Exception:
            continue
        if (now - t).total_seconds() >= 7200 and (best is None or t > best[0]):
            best = (t, str(vid))
    return best[1] if best else None


def check(which="current", video=None, out=print):
    env = "FB_PAGE_TOKEN_NEW" if which == "new" else "FB_PAGE_TOKEN"
    tok = os.getenv(env, "")
    app_id, app_secret, page_id = os.getenv("FB_APP_ID", ""), os.getenv("FB_APP_SECRET", ""), os.getenv("FB_PAGE_ID", "")
    red = Redactor(tok, app_secret, f"{app_id}|{app_secret}")
    say = lambda s="": out(red(s))  # noqa: E731
    report = {"which": which, "secret": env}

    if not tok:
        say(f"[check-token] {env} is not set; nothing to check")
        return 2, report
    if not (app_id and app_secret):
        say("[check-token] FB_APP_ID / FB_APP_SECRET missing; cannot ask Meta about the token")
        return 2, report

    d, err = graph_get("debug_token", {"input_token": tok}, f"{app_id}|{app_secret}", red)
    if err:
        say(f"[check-token] debug_token failed: {err}")
        return 2, report
    d = d.get("data", {})
    scopes = set(d.get("scopes") or [])
    exp, exp_days = _when(d.get("expires_at"))
    dexp, dexp_days = _when(d.get("data_access_expires_at"))
    report.update(valid=bool(d.get("is_valid")), type=d.get("type"), app_ok=str(d.get("app_id")) == app_id,
                  page_ok=(str(d.get("profile_id")) == page_id) if page_id else None,
                  expires=exp, expires_days=exp_days, data_access_expires=dexp, data_access_days=dexp_days,
                  scopes=sorted(scopes))

    say(f"[check-token] checking {env}")
    say(f"[check-token] valid: {report['valid']}   type: {report['type']}   app matches: {report['app_ok']}   "
        f"Page matches: {report['page_ok']}")
    say(f"[check-token] expires: {exp}" + (f" ({exp_days} days)" if exp_days is not None else "")
        + f"   data access expires: {dexp}" + (f" ({dexp_days} days)" if dexp_days is not None else ""))
    if d.get("error"):
        say(f"[check-token] Meta says: {d['error'].get('message', '')[:160]}")
    for group, perms in (("publishing", PUBLISH), ("insights", INSIGHTS)):
        for p, why in perms.items():
            say(f"[check-token]   {'OK     ' if p in scopes else 'MISSING'} {p:<24} {why}")
    for p, why in NOT_NEEDED.items():
        say(f"[check-token]   {'present' if p in scopes else 'absent '} {p:<24} {why}")
    extra = sorted(scopes - set(PUBLISH) - set(INSIGHTS) - set(NOT_NEEDED))
    if extra:
        say(f"[check-token]   other permissions on the token (not used by this repo): {', '.join(extra)}")

    vid = video or recent_reel()
    if vid:
        params = {"metric": "blue_reels_play_count"}          # the pipeline's own call: no period (lifetime)
        ins, err, kind, info = _graph(f"{vid}/video_insights", params, tok, red)
        if kind in ("network", "rate_limit", "temporary"):   # only these are retried, once
            say(f"[check-token] insights call hit a {kind.replace('_', ' ')} ({err}); retrying once in {RETRY_WAIT}s")
            time.sleep(RETRY_WAIT)
            ins, err, kind, info = _graph(f"{vid}/video_insights", params, tok, red)
        status = info["status"]
        # a record that lets anyone repeat the test (never a token)
        say(f"[check-token] insights record: {datetime.now(timezone.utc).isoformat(timespec='seconds')}  "
            f"GET {GRAPH.rsplit('/', 1)[-1]}/{vid}/video_insights metric={params['metric']} (period not set)  "
            f"HTTP {status if status is not None else 'none'}  Meta code {info['code']}  subcode {info['subcode']}  "
            f"is_transient {info['is_transient']}  outcome {kind or 'ok'}  "
            f"permissions on token: {', '.join(sorted(scopes)) or 'none'}")
        if err:
            report["insights"] = {"permission": "permission", "network": "inconclusive", "rate_limit": "inconclusive",
                                  "temporary": "inconclusive"}.get(kind, "error")
            report["insights_kind"] = kind
            say(f"[check-token] insights test on Reel {vid}: {report['insights'].upper()} ({kind}) - {err}")
        else:
            vals = [(m.get("name"), (m.get("values") or [{}])[0].get("value")) for m in ins.get("data", [])]
            if any(isinstance(v, (int, float)) for _, v in vals):
                report["insights"] = "ok"
                say(f"[check-token] insights test on Reel {vid}: OK {vals}")
            else:   # an empty answer is not evidence that insights work, nor proof of a permission problem
                report["insights"] = "empty"
                say(f"[check-token] insights test on Reel {vid}: NO DATA (HTTP {status}, Meta answered without a number)")
    else:
        report["insights"] = "skipped"
        say("[check-token] insights test skipped: no published Reel found in posted.json")

    publish_ok = report["valid"] and report["app_ok"] and report["page_ok"] is not False and set(PUBLISH) <= scopes
    report["publishing_ok"] = publish_ok
    # The replacement exists to add insights, so missing them is a failure. Any token that HAS read_insights must
    # also really read them: we rely on a live test (6 Dec 2026) showing pages_manage_engagement is not needed,
    # although Meta's reference lists it, so the daily run must notice if Meta starts enforcing it.
    insights_required = which == "new" or "read_insights" in scopes
    outcome = report["insights"]
    insights_missing = not set(INSIGHTS) <= scopes or outcome in ("permission", "inconclusive", "error", "empty")
    if insights_required and insights_missing:
        if not set(INSIGHTS) <= scopes:
            why = "the token does not have read_insights"
        elif outcome == "permission" and "pages_manage_engagement" not in scopes:
            why = ("Meta refused it for permissions although read_insights is granted; "
                   "Meta may now require pages_manage_engagement (its reference lists it)")
        elif outcome == "permission":
            why = "Meta refused it for permissions"
        elif outcome == "inconclusive":
            why = (f"the check could not complete ({report.get('insights_kind', '').replace('_', ' ')}, after one retry); "
                   "this is not a permission verdict, the next run checks again")
        elif outcome == "empty":
            why = ("Meta answered without a number; this is not a permission verdict "
                   "(a very new Reel or an unavailable metric can do this), check by hand")
        else:
            why = "Meta returned an error that is not a permission refusal; see the message above"
        say(f"[check-token] PROBLEM: this token cannot read Reel insights: {why}")
    expiring = exp_days is not None and exp_days < WARN_DAYS
    report["expiring_soon"] = expiring
    if expiring:
        say(f"[check-token] WARNING: the token expires in {exp_days} days; replace it before then")
    say(f"[check-token] VERDICT publishing: {'OK' if publish_ok else 'PROBLEM'}   "
        f"insights: {report['insights'].upper()}   "
        f"expiry: {exp if exp == 'never' else f'{exp} ({exp_days} days)'}")
    _summary(report, red)
    bad = not publish_ok or expiring or (insights_required and insights_missing)
    return (1 if bad else 0), report


def _summary(report, red):
    path = os.getenv("GITHUB_STEP_SUMMARY")
    if not path:
        return
    rows = [("Token checked", report["secret"]), ("Valid", report.get("valid")), ("Type", report.get("type")),
            ("App / Page match", f"{report.get('app_ok')} / {report.get('page_ok')}"),
            ("Expires", f"{report.get('expires')} ({report.get('expires_days')} days)"),
            ("Data access expires", f"{report.get('data_access_expires')} ({report.get('data_access_days')} days)"),
            ("Publishing permissions", "OK" if report.get("publishing_ok") else "PROBLEM"),
            ("Insights test", report.get("insights")),
            ("Permissions", ", ".join(report.get("scopes", [])))]
    text = "### Page token check (read-only)\n\n| Item | Result |\n| --- | --- |\n" + \
           "".join(f"| {k} | {v} |\n" for k, v in rows)
    with open(path, "a", encoding="utf-8") as f:
        f.write(red(text))


def selection(out=print) -> int:
    """Run pipeline/token.py's real choice for each case, with real answers from Meta. Read-only."""
    sys.path.insert(0, str(ROOT))
    from pipeline import token as tk
    old, real_new = os.getenv("FB_PAGE_TOKEN", ""), os.getenv("FB_PAGE_TOKEN_NEW", "")
    app_id, app_secret = os.getenv("FB_APP_ID", ""), os.getenv("FB_APP_SECRET", "")
    red = Redactor(old, real_new, app_secret, f"{app_id}|{app_secret}")
    # Third case: the old token as the replacement. Meta records permissions per app and user, so once the user
    # grants read_insights, the old Page token reports it too. Ask Meta first and expect what its answer implies:
    # missing a permission -> fall back to FB_PAGE_TOKEN; all four -> use the replacement.
    old_ok, old_why = tk._usable(old, app_id, app_secret, tk.config.FB_PAGE_ID) if old else (False, "not set")
    third = (("replacement = the old token (Meta now reports all four permissions on it too)", old, "FB_PAGE_TOKEN_NEW")
             if old_ok else (f"replacement = the old token ({old_why})", old, "FB_PAGE_TOKEN"))
    cases = [("replacement not set", "", "FB_PAGE_TOKEN"),
             ("replacement is a made-up invalid value", "not-a-real-token-0000", "FB_PAGE_TOKEN"),
             third]
    if real_new:
        cases.append(("the real FB_PAGE_TOKEN_NEW secret", real_new, "FB_PAGE_TOKEN_NEW"))
    else:
        out("[selection] FB_PAGE_TOKEN_NEW is not saved yet: the real-replacement case is skipped")
    bad = 0
    try:
        for label, value, expect in cases:
            os.environ["FB_PAGE_TOKEN_NEW"] = value
            buf = io.StringIO()
            with redirect_stdout(buf):
                tk.choose(app_id, app_secret)
            said = buf.getvalue().strip().replace("\n", " ")
            got = "FB_PAGE_TOKEN_NEW" if "using FB_PAGE_TOKEN_NEW" in said else "FB_PAGE_TOKEN"
            ok = got == expect
            bad += not ok
            out(red(f"[selection] {'OK  ' if ok else 'FAIL'} {label}: a run would use {got} | {said}"))
    finally:
        if real_new:
            os.environ["FB_PAGE_TOKEN_NEW"] = real_new
        else:
            os.environ.pop("FB_PAGE_TOKEN_NEW", None)
    return 1 if bad else 0


def main(argv):
    which = next((w for w in ("all", "current", "new", "selection") if w in argv), "all")
    video = argv[argv.index("--video") + 1] if "--video" in argv and argv.index("--video") + 1 < len(argv) else None
    if video and not video.isdigit():
        video = None
    red = Redactor(os.getenv("FB_PAGE_TOKEN", ""), os.getenv("FB_PAGE_TOKEN_NEW", ""), os.getenv("FB_APP_SECRET", ""))
    try:
        if which == "selection":
            code = selection(out=lambda s: print(red(s)))
        elif which == "all":
            code, _ = check("current", video)
            if os.getenv("FB_PAGE_TOKEN_NEW"):
                code = max(code, check("new", video)[0])
        else:
            code, _ = check(which, video)
    except Exception as e:  # never let a traceback (which can hold a URL) reach the log
        print(red(f"[check-token] unexpected {type(e).__name__}: {e}"))
        code = 2
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
