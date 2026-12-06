"""Publish a Reel to the Page: start -> upload bytes -> finish -> final status. Reels Publishing API.

Safety rules:
- start and upload may be retried freely: nothing is visible on the Page until `finish`.
- upload resumes from the byte offset Facebook reports, so a dropped connection does not restart from 0.
- finish is retried only on 5xx / network errors, never on 4xx (a 4xx means the request itself is wrong).
- every failure raises PublishError with the video id (if one exists) and the phase, so the caller can
  record it and decide whether the slot may be retried (start/upload) or must not be (finish/status).
- AI disclosure: `is_ai_generated` is sent on finish when config.FB_AI_LABEL is on (Meta asks for a label on
  realistic AI video or audio; our voice-over is AI). If Facebook rejects the parameter, finish is sent once
  more without it and a warning is printed, so a label problem can never block publishing.
"""
import time
from pathlib import Path

import requests

from . import config

RETRY_STATUS = {500, 502, 503, 504}
LAST_STATUS: dict = {}   # final status of the last publish, saved into posted.json by the caller


class PublishError(RuntimeError):
    def __init__(self, msg: str, video_id: str | None = None, phase: str = ""):
        super().__init__(msg)
        self.video_id = video_id
        self.phase = phase   # start | upload | finish | status


def _post(url, retries=2, wait=5, **kw):
    """POST with a few retries on 5xx and network errors. Returns the last response (or raises the last error)."""
    for i in range(retries + 1):
        try:
            r = requests.post(url, **kw)
            if r.status_code in RETRY_STATUS and i < retries:
                print(f"[facebook] {r.status_code} from {url.split('/')[-1]}, retry {i + 1}")
                time.sleep(wait * (i + 1))
                continue
            return r
        except (requests.ConnectionError, requests.Timeout) as e:
            if i == retries:
                raise
            print(f"[facebook] network error ({type(e).__name__}), retry {i + 1}")
            time.sleep(wait * (i + 1))


def _status(video_id: str, tok: str) -> dict:
    try:
        return requests.get(f"{config.GRAPH}/{video_id}", params={"fields": "status"}, timeout=30,
                            headers={"Authorization": f"Bearer {tok}"}).json().get("status", {}) or {}
    except Exception as e:
        print(f"[facebook] status read failed: {type(e).__name__}")
        return {}


def _upload(video: Path, video_id: str, tok: str, attempts: int = 3, wait: int = 5):
    size = video.stat().st_size
    offset = 0
    for i in range(attempts):
        try:
            with open(video, "rb") as f:
                f.seek(offset)
                up = requests.post(f"{config.RUPLOAD}/{video_id}",
                                   headers={"Authorization": f"OAuth {tok}", "offset": str(offset),
                                            "file_size": str(size)},
                                   data=f, timeout=600)
            if up.ok:
                return
            err = f"{up.status_code} {up.text[:200]}"
        except (requests.ConnectionError, requests.Timeout) as e:
            err = type(e).__name__
        print(f"[facebook] upload attempt {i + 1} failed: {err}")
        if i + 1 == attempts:
            raise PublishError(f"upload failed: {err}", video_id, "upload")
        time.sleep(wait * (i + 1))
        done = (_status(video_id, tok).get("uploading_phase") or {}).get("bytes_transferred")
        offset = int(done) if str(done or "").isdigit() and 0 <= int(done) < size else 0
        print(f"[facebook] resuming upload at byte {offset}")


def publish_reel(video: Path, description: str, state: str = "PUBLISHED", publish_at: int | None = None,
                 ai_generated: bool | None = None, poll: int = 30, poll_wait: int = 10) -> str:
    """state: PUBLISHED | DRAFT | SCHEDULED (with publish_at = unix time, >= 10 min ahead). Returns the video id."""
    if config.BRANCH != "main":   # a feature branch can never publish, schedule or draft anything on the Page
        raise PublishError(f"publishing is disabled on branch '{config.BRANCH}'", None, "guard")
    LAST_STATUS.clear()
    base = f"{config.GRAPH}/{config.FB_PAGE_ID}/video_reels"
    tok = config.FB_PAGE_TOKEN
    ai = config.FB_AI_LABEL if ai_generated is None else ai_generated

    try:
        r = _post(base, data={"upload_phase": "start", "access_token": tok}, timeout=30)
        body = r.json() if r.ok else {}
    except Exception as e:
        raise PublishError(f"start failed: {type(e).__name__}", None, "start")
    if "video_id" not in body:
        raise PublishError(f"start failed: {r.status_code} {r.text[:200]}", None, "start")
    video_id = body["video_id"]

    _upload(video, video_id, tok)

    fin = {"upload_phase": "finish", "video_id": video_id, "video_state": state,
           "description": description, "access_token": tok}
    if state == "SCHEDULED":
        fin["scheduled_publish_time"] = str(int(publish_at))
    if ai:
        fin["is_ai_generated"] = "true"
    try:
        r = _post(base, data=fin, timeout=60)
        if r.status_code == 400 and ai and "is_ai_generated" in r.text:
            print(f"[facebook] WARNING: AI label not accepted ({r.text[:160]}); finishing without it")
            fin.pop("is_ai_generated")
            ai = False
            r = _post(base, data=fin, timeout=60)
    except Exception as e:
        raise PublishError(f"finish failed: {type(e).__name__}", video_id, "finish")
    if r.status_code >= 400:
        raise PublishError(f"finish failed {r.status_code}: {r.text[:300]}", video_id, "finish")

    st = {}
    for _ in range(poll):
        st = _status(video_id, tok)
        if st.get("processing_phase", {}).get("status") == "error":
            LAST_STATUS.update({"video_status": "error", "ai_label": ai})
            raise PublishError(f"processing error: {st}", video_id, "status")
        if st.get("video_status") in ("ready", "published") or st.get("publishing_phase", {}).get("status") == "complete":
            break
        time.sleep(poll_wait)
    LAST_STATUS.update({"video_status": st.get("video_status", "unknown"),
                        "publishing": (st.get("publishing_phase") or {}).get("status", ""),
                        "ai_label": ai})
    return video_id
