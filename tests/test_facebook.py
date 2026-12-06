"""Publishing: retries, AI label, final status, and errors that carry the video id and phase."""
import unittest
from pathlib import Path
from unittest import mock

from pipeline import config, facebook


class Resp:
    def __init__(self, code=200, body=None, text=""):
        self.status_code, self._body = code, body or {}
        self.text = text or str(body)
        self.ok = code < 400
        self.content = b"x"

    def json(self):
        return self._body


class FacebookTests(unittest.TestCase):
    def setUp(self):
        config.FB_PAGE_ID, config.FB_PAGE_TOKEN = "page", "tok"
        self._branch, config.BRANCH = config.BRANCH, "main"   # publish_reel refuses off main
        self.addCleanup(setattr, config, "BRANCH", self._branch)
        self.video = Path(__file__)   # any small file stands in for the mp4
        self.sleep = mock.patch("pipeline.facebook.time.sleep").start()
        self.addCleanup(mock.patch.stopall)

    def run_publish(self, posts, gets, **kw):
        post = mock.patch("pipeline.facebook.requests.post", side_effect=posts).start()
        mock.patch("pipeline.facebook.requests.get", side_effect=gets).start()
        return post, facebook.publish_reel(self.video, "cap", **kw)

    def ready(self):
        return Resp(200, {"status": {"video_status": "ready"}})

    def test_happy_path_sends_ai_label_and_records_status(self):
        post, vid = self.run_publish([Resp(200, {"video_id": "v1"}), Resp(200, {"success": True}),
                                      Resp(200, {"success": True})], [self.ready()], ai_generated=True)
        self.assertEqual(vid, "v1")
        finish = post.call_args_list[2].kwargs["data"]
        self.assertEqual(finish["is_ai_generated"], "true")
        self.assertEqual(facebook.LAST_STATUS["video_status"], "ready")
        self.assertTrue(facebook.LAST_STATUS["ai_label"])

    def test_rejected_ai_label_falls_back_without_it(self):
        post, vid = self.run_publish([Resp(200, {"video_id": "v1"}), Resp(200, {"success": True}),
                                      Resp(400, text="(#100) Unknown param is_ai_generated"),
                                      Resp(200, {"success": True})], [self.ready()], ai_generated=True)
        self.assertEqual(vid, "v1")
        self.assertNotIn("is_ai_generated", post.call_args_list[3].kwargs["data"])
        self.assertFalse(facebook.LAST_STATUS["ai_label"])

    def test_finish_5xx_is_retried(self):
        _, vid = self.run_publish([Resp(200, {"video_id": "v1"}), Resp(200, {"success": True}),
                                   Resp(503, text="busy"), Resp(200, {"success": True})], [self.ready()],
                                  ai_generated=False)
        self.assertEqual(vid, "v1")

    def test_finish_4xx_raises_with_video_id_and_phase(self):
        with self.assertRaises(facebook.PublishError) as cm:
            self.run_publish([Resp(200, {"video_id": "v1"}), Resp(200, {"success": True}),
                              Resp(400, text="bad")], [], ai_generated=False)
        self.assertEqual((cm.exception.video_id, cm.exception.phase), ("v1", "finish"))

    def test_start_failure_has_no_video_id(self):
        with self.assertRaises(facebook.PublishError) as cm:
            self.run_publish([Resp(403, text="denied")], [])
        self.assertEqual((cm.exception.video_id, cm.exception.phase), (None, "start"))

    def test_upload_resumes_from_reported_offset(self):
        posts = [Resp(200, {"video_id": "v1"}), Resp(500, text="x"), Resp(200, {"success": True}),
                 Resp(200, {"success": True})]
        gets = [Resp(200, {"status": {"uploading_phase": {"bytes_transferred": 10}}}), self.ready()]
        post, vid = self.run_publish(posts, gets, ai_generated=False)
        self.assertEqual(post.call_args_list[2].kwargs["headers"]["offset"], "10")

    def test_processing_error_raises_status_phase(self):
        with self.assertRaises(facebook.PublishError) as cm:
            self.run_publish([Resp(200, {"video_id": "v1"}), Resp(200, {"success": True}),
                              Resp(200, {"success": True})],
                             [Resp(200, {"status": {"processing_phase": {"status": "error"}}})], ai_generated=False)
        self.assertEqual(cm.exception.phase, "status")


if __name__ == "__main__":
    unittest.main()
