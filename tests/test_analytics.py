"""Insights: one combined call per Reel; stop asking when the token lacks read_insights; reach asked separately."""
import unittest
from unittest import mock

from pipeline import analytics


class AnalyticsTests(unittest.TestCase):
    def setUp(self):
        analytics._STATE["no_permission"] = False
        analytics._ERR.clear()

    def fake_get(self, responses):
        calls = []

        def _get(path, tok, **params):
            calls.append((path, params.get("metric") or params.get("fields")))
            return responses(path, params)
        return calls, _get

    def test_missing_permission_stops_further_insights_calls(self):
        denied = {"error": '{"error":{"message":"(#200) read_insights permission missing","code":200}}'}
        calls, g = self.fake_get(lambda p, q: denied if "video_insights" in p else {"likes": {"summary": {"total_count": 3}}})
        with mock.patch("pipeline.analytics._get", side_effect=g):
            a = analytics.video_stats("v1", "t")
            b = analytics.video_stats("v2", "t")
        insight_calls = [c for c in calls if "video_insights" in c[0]]
        self.assertEqual(len(insight_calls), 1)          # one refused call, then nothing more this run
        self.assertEqual(a.get("likes"), 3)
        self.assertEqual(b.get("likes"), 3)

    def test_combined_call_and_separate_reach(self):
        def resp(p, q):
            if "video_insights" in p and "," in (q.get("metric") or ""):
                return {"data": [{"name": "blue_reels_play_count", "values": [{"value": 420}]},
                                 {"name": "post_video_avg_time_watched", "values": [{"value": 6400}]}]}
            if q.get("metric") == "post_impressions_unique":
                return {"data": [{"name": "post_impressions_unique", "values": [{"value": 900}]}]}
            return {}
        calls, g = self.fake_get(resp)
        with mock.patch("pipeline.analytics._get", side_effect=g):
            s = analytics.video_stats("v1", "t")
        self.assertEqual(s["plays"], 420)
        self.assertEqual(s["avg_watch_s"], 6.4)
        self.assertEqual(s["reach"], 900)
        self.assertNotIn("post_impressions_unique", [c[1] for c in calls if c[1] and "," in c[1]][0])

    def test_invalid_metric_falls_back_per_metric(self):
        def resp(p, q):
            m = q.get("metric") or ""
            if "," in m:
                return {"error": '{"error":{"message":"(#100) The value must be a valid insights metric","code":100}}'}
            if m == "blue_reels_play_count":
                return {"data": [{"name": m, "values": [{"value": 77}]}]}
            return {"error": "x"}
        calls, g = self.fake_get(resp)
        with mock.patch("pipeline.analytics._get", side_effect=g):
            s = analytics.video_stats("v1", "t")
        self.assertEqual(s["plays"], 77)
        self.assertFalse(analytics._STATE["no_permission"])


if __name__ == "__main__":
    unittest.main()
