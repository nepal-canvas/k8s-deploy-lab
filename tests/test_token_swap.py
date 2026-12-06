"""Token migration: the replacement is used only when present and valid; otherwise the old token, unchanged.
Nothing refreshes, stores, prints or commits a token; a branch cannot publish or delete."""
import io
import os
import re
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import requests

from pipeline import config, facebook, token
from scripts import check_token as ct

ROOT = Path(__file__).resolve().parent.parent
PUBLISHING = ["post.yml", "post-link.yml", "fb-admin.yml", "voice-test.yml"]
OLD, NEW, SECRET = "EAAoldTokenValue1234567890", "EAAnewTokenValue0987654321", "f" * 32
ENV = {"FB_PAGE_TOKEN": OLD, "FB_APP_ID": "111222333", "FB_APP_SECRET": SECRET, "FB_PAGE_ID": "555"}
GOOD = {"is_valid": True, "app_id": "111222333", "profile_id": "555", "type": "PAGE", "expires_at": 0,
        "scopes": ["pages_show_list", "pages_read_engagement", "pages_manage_posts", "read_insights"]}


class Resp:
    def __init__(self, body, status=200):
        self._b, self.status_code, self.ok = body, status, status < 300

    def json(self):
        return self._b


class ChooseTests(unittest.TestCase):
    def pick(self, env, debug=None, exc=None):
        calls = []

        def fake_get(url, params=None, headers=None, timeout=None):
            calls.append((url, dict(params or {}), dict(headers or {})))
            if exc:
                raise exc
            if debug is None:
                return Resp({"error": {"message": f"bad token {NEW}"}}, 400)
            return Resp({"data": debug})
        with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(config, "FB_PAGE_ID", "555"), \
                mock.patch("requests.get", side_effect=fake_get), mock.patch("requests.post", side_effect=AssertionError), \
                redirect_stdout(io.StringIO()) as out:
            tok = token.refresh_if_needed(ENV["FB_APP_ID"], SECRET)
        text = out.getvalue()
        for s in (OLD, NEW, SECRET):
            self.assertNotIn(s, text)
        return tok, text, calls

    def test_no_replacement_uses_old_without_any_network_call(self):
        tok, text, calls = self.pick({**ENV, "FB_PAGE_TOKEN_NEW": ""})
        self.assertEqual(tok, OLD)
        self.assertEqual(calls, [])
        self.assertIn("using FB_PAGE_TOKEN", text)

    def test_valid_replacement_is_used(self):
        tok, text, calls = self.pick({**ENV, "FB_PAGE_TOKEN_NEW": NEW}, debug=GOOD)
        self.assertEqual(tok, NEW)
        self.assertIn("using FB_PAGE_TOKEN_NEW", text)
        self.assertEqual(calls[0][1], {"input_token": NEW})          # the app token travels only in the header
        self.assertTrue(calls[0][2]["Authorization"].startswith("Bearer 111222333|"))

    def test_four_permissions_are_enough_and_the_fifth_is_never_required(self):
        from pipeline import token as tokmod
        self.assertEqual(tokmod.REQUIRED_PERMS, {"pages_show_list", "pages_read_engagement",
                                                 "pages_manage_posts", "read_insights"})
        self.assertNotIn("pages_manage_engagement", tokmod.REQUIRED_PERMS)
        tok, text, _ = self.pick({**ENV, "FB_PAGE_TOKEN_NEW": NEW}, debug=GOOD)           # exactly four
        self.assertEqual(tok, NEW)
        self.assertIn("all four permissions", text)
        extra = {**GOOD, "scopes": GOOD["scopes"] + ["pages_manage_engagement"]}           # four + the fifth
        tok, _, _ = self.pick({**ENV, "FB_PAGE_TOKEN_NEW": NEW}, debug=extra)
        self.assertEqual(tok, NEW)

    def test_invalid_replacement_falls_back(self):
        for debug, reason in [({**GOOD, "is_valid": False}, "not valid"),
                              ({**GOOD, "profile_id": "999"}, "different Page"),
                              ({**GOOD, "app_id": "42"}, "different app"),
                              ({**GOOD, "scopes": ["read_insights"]}, "pages_manage_posts"),
                              ({**GOOD, "scopes": GOOD["scopes"][:3]}, "missing read_insights"),
                              (None, "not valid")]:
            tok, text, _ = self.pick({**ENV, "FB_PAGE_TOKEN_NEW": NEW}, debug=debug)
            self.assertEqual(tok, OLD, reason)
            self.assertIn(reason, text)
            self.assertIn("using FB_PAGE_TOKEN", text)

    def test_check_failure_falls_back_and_hides_the_url(self):
        boom = requests.ConnectionError(f"url: /debug_token?input_token={NEW}&x={SECRET}")
        tok, text, _ = self.pick({**ENV, "FB_PAGE_TOKEN_NEW": NEW}, exc=boom)
        self.assertEqual(tok, OLD)
        self.assertIn("could not verify it (ConnectionError)", text)

    def test_token_module_has_no_exchange_store_or_print(self):
        src = (ROOT / "pipeline" / "token.py").read_text()
        for word in ("oauth/access_token", "fb_exchange_token", "openssl", "write_bytes", "write_text",
                     "print(tok", "print(new", "print(old", "{tok}", "{new}", "{old}"):
            self.assertNotIn(word, src)


class SelectionModeTests(unittest.TestCase):
    """check_token.py selection: the real choice in pipeline/token.py, per case, with Meta's answers faked here."""

    def run_selection(self, new_scopes=None, old_scopes=None):
        def fake_get(url, params=None, headers=None, timeout=None):
            tok = (params or {}).get("input_token")
            if tok == OLD:
                return Resp({"data": {**GOOD, "scopes": old_scopes or GOOD["scopes"][:3]}})
            if tok == NEW:
                return Resp({"data": {**GOOD, "scopes": new_scopes or GOOD["scopes"]}})
            return Resp({"error": {"message": "Invalid OAuth access token - Cannot parse access token", "code": 190}}, 400)
        env = {**ENV, "FB_PAGE_TOKEN_NEW": NEW if new_scopes is not False else ""}
        with mock.patch.dict(os.environ, env), mock.patch.object(config, "FB_PAGE_ID", "555"), \
                mock.patch("requests.get", side_effect=fake_get), redirect_stdout(io.StringIO()) as out:
            code = ct.main(["selection"])
            after = os.environ.get("FB_PAGE_TOKEN_NEW")
        text = out.getvalue()
        for s in (OLD, NEW, SECRET):
            self.assertNotIn(s, text)
        return code, text, after

    def test_all_cases_choose_as_expected(self):
        code, text, after = self.run_selection()
        self.assertEqual(code, 0)
        self.assertEqual(text.count("[selection] OK"), 4)
        self.assertIn("replacement not set: a run would use FB_PAGE_TOKEN", text)
        self.assertIn("made-up invalid value: a run would use FB_PAGE_TOKEN", text)
        self.assertIn("the old token (missing read_insights): a run would use FB_PAGE_TOKEN |", text)
        self.assertIn("the real FB_PAGE_TOKEN_NEW secret: a run would use FB_PAGE_TOKEN_NEW", text)
        self.assertEqual(after, NEW)   # the environment is restored

    def test_old_token_that_gained_the_permissions_is_expected_to_be_used(self):
        # what happened on 6 Dec: granting read_insights to the app also showed it on the old Page token
        code, text, _ = self.run_selection(old_scopes=GOOD["scopes"])
        self.assertEqual(code, 0)
        self.assertEqual(text.count("[selection] OK"), 4)
        self.assertIn("the old token (Meta now reports all four permissions on it too): a run would use "
                      "FB_PAGE_TOKEN_NEW", text)

    def test_real_replacement_without_insights_is_reported_as_failure(self):
        code, text, _ = self.run_selection(new_scopes=GOOD["scopes"][:3])
        self.assertEqual(code, 1)
        self.assertIn("[selection] FAIL the real FB_PAGE_TOKEN_NEW secret", text)

    def test_without_replacement_three_cases_run(self):
        code, text, after = self.run_selection(new_scopes=False)
        self.assertEqual(code, 0)
        self.assertEqual(text.count("[selection] OK"), 3)
        self.assertIn("not saved yet", text)
        self.assertIsNone(after)


class RepoRulesTests(unittest.TestCase):
    def test_fb_admin_runs_check_token_read_only(self):
        text = (ROOT / ".github" / "workflows" / "fb-admin.yml").read_text()
        self.assertIn("delete|stats|list|status|check-token)", text)
        self.assertIn("WHICH=$(printf '%s' \"$ARGS\" | tr -cd 'a-z-')", text)
        self.assertIn('python scripts/check_token.py "${WHICH:-all}"; exit $?', text)

    def test_token_check_has_no_test_only_trigger(self):
        text = (ROOT / ".github" / "workflows" / "token-check.yml").read_text()
        self.assertNotIn("push:", text)
        self.assertIn("workflow_dispatch:", text)
        self.assertIn("schedule:", text)

    def test_publishing_workflows_keep_old_line_and_add_replacement(self):
        for wf in PUBLISHING:
            lines = [ln.strip() for ln in (ROOT / ".github" / "workflows" / wf).read_text().splitlines()
                     if ln.strip().startswith("FB_PAGE_TOKEN")]
            self.assertEqual(len(lines), 2, wf)
            self.assertEqual(lines[0], "FB_PAGE_TOKEN: ${{ secrets.FB_PAGE_TOKEN }}", wf)
            self.assertTrue(lines[1].startswith("FB_PAGE_TOKEN_NEW: ${{ secrets.FB_PAGE_TOKEN_NEW }}"), wf)

    def test_save_state_never_commits_token_files(self):
        src = (ROOT / "scripts" / "save_state.py").read_text()
        self.assertNotIn("token", re.search(r"^FILES = (\[.*?\])", src, re.M).group(1))
        add_loop = re.search(r'for f in \[(.*?)\]:\n\s+if \(ROOT / f\)\.exists\(\):\n\s+git\("add"', src).group(1)
        self.assertNotIn("token", add_loop)

    def test_gitignore_blocks_token_files(self):
        ignored = (ROOT / ".gitignore").read_text().split()
        self.assertIn("token.enc", ignored)
        self.assertIn("token.json", ignored)

    def test_no_workflow_echoes_a_secret_or_uploads_token_files(self):
        for p in (ROOT / ".github" / "workflows").glob("*.yml"):
            text = p.read_text()
            self.assertNotRegex(text, r"echo .*\$\{\{ *secrets\.", p.name)
            self.assertNotIn("token.enc", text, p.name)
            found = re.findall(r"upload-artifact[\s\S]*?path: \|\n((?:[ ]+[^\s:]+\n)+)", text)
            if "upload-artifact" in text:
                self.assertTrue(found and "out/" in found[0], p.name)
            for paths in re.findall(r"upload-artifact[\s\S]*?path: \|\n((?:[ ]+[^\s:]+\n)+)", text):
                self.assertNotIn("token", paths, p.name)

    def test_branch_cannot_publish(self):
        with mock.patch.object(config, "BRANCH", "token-swap"), mock.patch("requests.post", side_effect=AssertionError):
            with self.assertRaises(facebook.PublishError) as cm:
                facebook.publish_reel(Path("x.mp4"), "d", "DRAFT")
        self.assertIn("disabled on branch", str(cm.exception))

    def test_no_graph_read_puts_the_token_in_a_url(self):
        for f in ["pipeline/facebook.py", "pipeline/analytics.py", "scripts/fb_admin.py", "pipeline/token.py",
                  "scripts/check_token.py"]:
            src = (ROOT / f).read_text()
            for call in re.findall(r"requests\.(?:get|delete)\([\s\S]*?\)\n", src):
                self.assertNotIn('"access_token"', call, f)

    def test_branch_cannot_delete(self):
        src = (ROOT / "scripts" / "fb_admin.py").read_text()
        self.assertRegex(src, r'if cmd == "delete" and config\.BRANCH != "main":\n\s+sys\.exit')


class DailyCheckTests(unittest.TestCase):
    """The daily token-check fails on an invalid token, a missing permission, or under 14 days to expiry."""

    def run_all(self, old_debug, new_debug=None, insights_ok=True):
        def fake_get(url, params=None, headers=None, timeout=None):
            if "debug_token" in url:
                return Resp({"data": new_debug if params.get("input_token") == NEW else old_debug})
            if insights_ok:
                return Resp({"data": [{"name": "blue_reels_play_count", "values": [{"value": 1}]}]})
            return Resp({"error": {"message": "(#200) read_insights permission missing", "code": 200}}, 403)
        env = {**ENV, "FB_PAGE_TOKEN_NEW": NEW if new_debug else ""}
        with mock.patch.dict(os.environ, env), mock.patch("requests.get", side_effect=fake_get), \
                redirect_stdout(io.StringIO()) as out:
            code = ct.main(["all", "--video", "1"])
        for s in (OLD, NEW, SECRET):
            self.assertNotIn(s, out.getvalue())
        return code, out.getvalue()

    def test_old_token_fine_without_insights_and_no_replacement(self):
        old = {**GOOD, "scopes": GOOD["scopes"][:3], "expires_at": int(time.time()) + 30 * 86400}
        self.assertEqual(self.run_all(old, insights_ok=False)[0], 0)

    def test_invalid_token_fails(self):
        self.assertEqual(self.run_all({**GOOD, "is_valid": False})[0], 1)

    def test_missing_publishing_permission_fails(self):
        self.assertEqual(self.run_all({**GOOD, "scopes": ["pages_show_list"]})[0], 1)

    def test_under_14_days_fails(self):
        code, text = self.run_all({**GOOD, "expires_at": int(time.time()) + 5 * 86400})
        self.assertEqual(code, 1)
        self.assertIn("WARNING: the token expires in", text)

    def test_replacement_without_insights_fails(self):
        today = {**GOOD, "scopes": GOOD["scopes"][:3]}          # today's real token: no read_insights
        code, text = self.run_all(today, new_debug=today, insights_ok=False)
        self.assertEqual(code, 1)
        new_part = text.split("checking FB_PAGE_TOKEN_NEW", 1)[1]
        self.assertIn("this token cannot read Reel insights", new_part)
        self.assertNotIn("PROBLEM", text.split("checking FB_PAGE_TOKEN_NEW", 1)[0])   # the old token is not blamed

    def test_good_replacement_passes_and_both_are_checked(self):
        code, text = self.run_all(GOOD, new_debug=GOOD)
        self.assertEqual(code, 0)
        self.assertIn("checking FB_PAGE_TOKEN\n", text)
        self.assertIn("checking FB_PAGE_TOKEN_NEW", text)


if __name__ == "__main__":
    unittest.main()
