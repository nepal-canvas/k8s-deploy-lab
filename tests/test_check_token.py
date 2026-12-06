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
       "read_insights"]   # the four the new token needs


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

    def test_fifth_permission_is_listed_as_not_needed(self):
        code, text, _ = self.run_check(lambda u: debug() if "debug_token" in u else INSIGHTS_OK)
        self.assertEqual(code, 0)
        self.assertIn("absent  pages_manage_engagement", text)
        self.assertNotIn("MISSING pages_manage_engagement", text)

    def test_granted_read_insights_but_refused_alerts_daily(self):
        # after promotion the current token has read_insights; if Meta starts requiring the fifth permission,
        # the daily check must fail and say why
        code, text, _ = self.run_check(lambda u: debug() if "debug_token" in u else INSIGHTS_DENIED)
        self.assertEqual(code, 1)
        self.assertIn("may now require pages_manage_engagement", text)
        self.assertNoSecrets(text)

    def test_empty_insights_answer_is_not_success(self):
        empty = Resp(200, {"data": []})
        code, text, _ = self.run_check(lambda u: debug() if "debug_token" in u else empty)
        self.assertEqual(code, 1)
        self.assertIn("NO DATA", text)

    # --- failures are labelled by kind; only a real permission refusal points at pages_manage_engagement ---
    def test_classify_kinds(self):
        self.assertEqual(ct.classify(None, None, None), "network")
        for status, code in ((429, None), (400, 4), (400, 17), (400, 32), (400, 613), (400, 80001)):
            self.assertEqual(ct.classify(status, code, {}), "rate_limit", (status, code))
        for status, code, err in ((500, None, {}), (503, 2, {}), (400, 1, {}), (400, 999, {"is_transient": True})):
            self.assertEqual(ct.classify(status, code, err), "temporary", (status, code))
        self.assertEqual(ct.classify(400, 190, {}), "token")
        for code in (10, 200, 283, 299):
            self.assertEqual(ct.classify(400, code, {}), "permission", code)
        self.assertEqual(ct.classify(400, 100, {}), "other")

    def _sequence(self, *insight_responses):
        seq = list(insight_responses)
        return lambda u: debug() if "debug_token" in u else (seq.pop(0) if len(seq) > 1 else seq[0])

    def test_rate_limit_is_retried_once_then_ok(self):
        limited = Resp(400, {"error": {"message": "(#32) Page request limit reached", "code": 32}})
        with mock.patch.object(ct, "RETRY_WAIT", 0):
            code, text, calls = self.run_check(self._sequence(limited, INSIGHTS_OK))
        self.assertEqual(code, 0)
        self.assertIn("retrying once", text)
        self.assertEqual(sum("video_insights" in c[0] for c in calls), 2)

    def test_persistent_rate_limit_is_inconclusive_not_permission(self):
        limited = Resp(400, {"error": {"message": "(#32) Page request limit reached", "code": 32}})
        with mock.patch.object(ct, "RETRY_WAIT", 0):
            code, text, _ = self.run_check(self._sequence(limited, limited))
        self.assertEqual(code, 1)
        self.assertIn("INCONCLUSIVE (rate_limit)", text)
        self.assertIn("not a permission verdict", text)
        self.assertNotIn("may now require pages_manage_engagement", text)

    def test_meta_outage_and_network_error_are_inconclusive(self):
        outage = Resp(500, {"error": {"message": "An unexpected error has occurred", "code": 2, "is_transient": True}})
        down = requests.ConnectionError("down")
        for blip in (outage, down):
            with mock.patch.object(ct, "RETRY_WAIT", 0):
                code, text, _ = self.run_check(self._sequence(blip, blip))
            self.assertEqual(code, 1)
            self.assertIn("INCONCLUSIVE", text)
            self.assertNotIn("may now require pages_manage_engagement", text)

    def test_empty_answer_alerts_without_blaming_permissions(self):
        code, text, _ = self.run_check(lambda u: debug() if "debug_token" in u else Resp(200, {"data": []}))
        self.assertEqual(code, 1)
        self.assertIn("not a permission verdict", text)
        self.assertNotIn("may now require pages_manage_engagement", text)

    def test_other_error_is_not_called_a_permission_problem(self):
        bad_metric = Resp(400, {"error": {"message": "(#100) The value must be a valid insights metric", "code": 100}})
        code, text, _ = self.run_check(lambda u: debug() if "debug_token" in u else bad_metric)
        self.assertEqual(code, 1)
        self.assertIn("not a permission refusal", text)
        self.assertNotIn("may now require pages_manage_engagement", text)

    def test_record_line_is_reproducible_and_has_no_token(self):
        code, text, _ = self.run_check(lambda u: debug() if "debug_token" in u else INSIGHTS_OK)
        line = [l for l in text.splitlines() if "insights record:" in l][0]
        for part in ("v23.0/999/video_insights", "metric=blue_reels_play_count", "HTTP 200",
                     "read_insights", "pages_manage_posts", "+00:00"):
            self.assertIn(part, line)
        self.assertNoSecrets(text)

    def test_record_line_keeps_meta_error_details(self):
        limited = Resp(400, {"error": {"message": "(#32) Page request limit reached", "code": 32,
                                       "error_subcode": 2446079, "is_transient": True}})
        with mock.patch.object(ct, "RETRY_WAIT", 0):
            _, text, _ = self.run_check(self._sequence(limited, limited))
        line = [l for l in text.splitlines() if "insights record:" in l][0]
        for part in ("HTTP 400", "Meta code 32", "subcode 2446079", "is_transient True", "outcome rate_limit",
                     "v23.0/999/video_insights", "metric=blue_reels_play_count"):
            self.assertIn(part, line)
        self.assertIn("(#32) Page request limit reached", text)   # the sanitised message is kept too
        self.assertNoSecrets(text)

    def test_current_token_without_insights_is_not_a_failure(self):
        # the real permissions of today's working token (read-only check, 6 Dec 2026)
        scopes = ["pages_show_list", "pages_read_engagement", "pages_manage_posts", "public_profile"]
        code, text, _ = self.run_check(lambda u: debug(scopes=scopes, expires=int(time.time()) + 40 * 86400)
                                       if "debug_token" in u else INSIGHTS_DENIED)
        self.assertEqual(code, 0)
        self.assertIn("MISSING read_insights", text)
        self.assertIn("insights: PERMISSION", text)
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
