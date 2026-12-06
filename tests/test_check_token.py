"""check_token.py: reports permissions, expiry and insights; never lets a token or the app secret reach output."""
import io
import json
import os
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import requests

from scripts import check_token as ct

TOK = "EAAFakePageToken1234567890abcdefXYZ"
NEW = "EAAOtherNewToken0987654321zyxwvuQ"
SECRET = "0123456789abcdef0123456789abcdef"
ENV = {"FB_PAGE_TOKEN": TOK, "FB_APP_ID": "111222333", "FB_APP_SECRET": SECRET, "FB_PAGE_ID": "555"}
ALL = ["pages_show_list", "pages_read_engagement", "pages_manage_posts",
       "read_insights", "pages_manage_engagement"]   # the five the new token needs


class Resp:
    def __init__(self, status, body):
        self.status_code, self._body, self.ok = status, body, 200 <= status < 300

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


def debug(valid=True, scopes=ALL, expires=0, data_exp=None, page="555", app="111222333"):
    return Resp(200, {"data": {"is_valid": valid, "type": "PAGE", "app_id": app, "profile_id": page,
                               "expires_at": expires, "data_access_expires_at": data_exp or int(time.time()) + 80 * 86400,
                               "scopes": scopes}})


INSIGHTS_OK = Resp(200, {"data": [{"name": "blue_reels_play_count", "values": [{"value": 42}]}]})
INSIGHTS_DENIED = Resp(400, {"error": {"message": "(#200) read_insights permission missing", "code": 200}})


class CheckTokenTests(unittest.TestCase):
    def run_check(self, responses, which="current", env=None, video="999"):
        calls = []

        def fake_get(url, params=None, headers=None, timeout=None):
            calls.append((url, dict(params or {}), dict(headers or {})))
            r = responses(url)
            if isinstance(r, Exception):
                raise r
            return r
        summary = tempfile.NamedTemporaryFile("r+", suffix=".md", delete=False)
        e = {**ENV, **(env or {}), "GITHUB_STEP_SUMMARY": summary.name}
        buf = io.StringIO()
        with mock.patch.dict(os.environ, e, clear=False), mock.patch("requests.get", side_effect=fake_get), \
                redirect_stdout(buf):
            code = ct.main([which, "--video", video] if video else [which])
        text = buf.getvalue() + Path(summary.name).read_text()
        os.unlink(summary.name)
        return code, text, calls

    def assertNoSecrets(self, text):
        for s in (TOK, NEW, SECRET, f"111222333|{SECRET}", "EAAFake", "EAAOther"):
            self.assertNotIn(s, text)

    def test_all_good(self):
        code, text, calls = self.run_check(lambda u: debug() if "debug_token" in u else INSIGHTS_OK)
        self.assertEqual(code, 0)
        self.assertIn("expires: never", text)
        self.assertIn("insights: OK", text)
        self.assertIn("OK      read_insights", text)
        self.assertNoSecrets(text)

    def test_current_token_without_insights_is_not_a_failure(self):
        # the real permissions of today's working token (read-only check, 6 Dec 2026)
        scopes = ["pages_show_list", "pages_read_engagement", "pages_manage_posts", "public_profile"]
        code, text, _ = self.run_check(lambda u: debug(scopes=scopes, expires=int(time.time()) + 40 * 86400)
                                       if "debug_token" in u else INSIGHTS_DENIED)
        self.assertEqual(code, 0)
        self.assertIn("MISSING read_insights", text)
        self.assertIn("insights: FAILED", text)
        self.assertIn("days)", text)
        self.assertIn("absent  publish_video", text)
        self.assertNotIn("MISSING publish_video", text)
        self.assertNoSecrets(text)

    def test_expiring_within_14_days_exits_1(self):
        code, text, _ = self.run_check(lambda u: debug(expires=int(time.time()) + 5 * 86400)
                                       if "debug_token" in u else INSIGHTS_OK)
        self.assertEqual(code, 1)
        self.assertIn("WARNING: the token expires in", text)

    def test_invalid_token_exits_1(self):
        code, text, _ = self.run_check(lambda u: debug(valid=False) if "debug_token" in u else INSIGHTS_DENIED)
        self.assertEqual(code, 1)
        self.assertIn("publishing: PROBLEM", text)

    def test_missing_publish_permission_exits_1(self):
        code, _, _ = self.run_check(lambda u: debug(scopes=["read_insights"]) if "debug_token" in u else INSIGHTS_OK)
        self.assertEqual(code, 1)

    def test_wrong_page_exits_1(self):
        code, _, _ = self.run_check(lambda u: debug(page="777") if "debug_token" in u else INSIGHTS_OK)
        self.assertEqual(code, 1)

    def test_network_error_with_token_in_message_is_redacted(self):
        boom = requests.ConnectionError(f"Max retries exceeded with url: /v23.0/debug_token?input_token={TOK}"
                                        f"&access_token=111222333|{SECRET}")
        code, text, _ = self.run_check(lambda u: boom)
        self.assertEqual(code, 2)
        self.assertIn("network error (ConnectionError)", text)
        self.assertNoSecrets(text)

    def test_meta_error_message_echoing_token_is_redacted(self):
        echo = Resp(400, {"error": {"message": f"Invalid OAuth access token {TOK} for app 111222333|{SECRET}", "code": 190}})
        code, text, _ = self.run_check(lambda u: echo)
        self.assertEqual(code, 2)
        self.assertNoSecrets(text)

    def test_unexpected_exception_is_redacted(self):
        with mock.patch.object(ct, "check", side_effect=RuntimeError(f"boom {TOK} {SECRET}")), \
                mock.patch.dict(os.environ, ENV), redirect_stdout(io.StringIO()) as buf:
            code = ct.main(["current"])
        self.assertEqual(code, 2)
        self.assertNoSecrets(buf.getvalue())

    def test_tokens_travel_in_headers_not_query_except_input_token(self):
        _, _, calls = self.run_check(lambda u: debug() if "debug_token" in u else INSIGHTS_OK)
        for url, params, headers in calls:
            self.assertNotIn("access_token", params)
            self.assertTrue(headers.get("Authorization", "").startswith("Bearer "))
        ins = [c for c in calls if "video_insights" in c[0]][0]
        self.assertEqual(ins[2]["Authorization"], f"Bearer {TOK}")

    def test_new_token_is_checked_separately(self):
        _, text, calls = self.run_check(lambda u: debug() if "debug_token" in u else INSIGHTS_OK,
                                        which="new", env={"FB_PAGE_TOKEN_NEW": NEW})
        self.assertIn("checking FB_PAGE_TOKEN_NEW", text)
        self.assertEqual(calls[0][1]["input_token"], NEW)
        self.assertNoSecrets(text)

    def test_new_token_missing(self):
        with mock.patch.dict(os.environ, {**ENV, "FB_PAGE_TOKEN_NEW": ""}), redirect_stdout(io.StringIO()) as buf:
            code = ct.main(["new"])
        self.assertEqual(code, 2)
        self.assertIn("FB_PAGE_TOKEN_NEW is not set", buf.getvalue())

    def test_writes_nothing_in_the_repo(self):
        before = {p: p.stat().st_mtime for p in ct.ROOT.glob("*") if p.is_file()}
        self.run_check(lambda u: debug() if "debug_token" in u else INSIGHTS_OK)
        after = {p: p.stat().st_mtime for p in ct.ROOT.glob("*") if p.is_file()}
        self.assertEqual(before, after)
        self.assertFalse((ct.ROOT / "token.enc").exists())

    def test_recent_reel_skips_future_and_deleted(self):
        rows = [{"fb_video_id": "1", "state": "PUBLISHED", "published_at": "2026-01-01T10:00:00+00:00"},
                {"fb_video_id": "2", "state": "DELETED", "published_at": "2026-01-02T10:00:00+00:00"},
                {"fb_video_id": "3", "state": "SCHEDULED", "published_at": "2099-01-01T10:00:00+00:00"}]
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "posted.json").write_text(json.dumps(rows))
            with mock.patch.object(ct, "ROOT", Path(d)):
                self.assertEqual(ct.recent_reel(), "1")


if __name__ == "__main__":
    unittest.main()
