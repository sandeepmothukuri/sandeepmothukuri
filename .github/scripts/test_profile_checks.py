"""Regression checks for the public profile. No network calls required."""
import datetime
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

scripts = Path(__file__).resolve().parent
metrics = runpy.run_path(str(scripts / "render-metrics-calendar.py"))
links = runpy.run_path(str(scripts / "verify-links.py"))


class ProfileChecks(unittest.TestCase):
    def test_rolling_window(self):
        today = datetime.datetime.now(datetime.timezone.utc).date()
        rows = [
            dict(date=(today - datetime.timedelta(days=n)).isoformat(), views=1, clones=2)
            for n in range(-1, 32)
        ]
        rows.append(dict(date=today.isoformat(), views=3, clones=1))
        self.assertEqual(metrics["repo_traffic_30d"](rows), (32, 59))
        self.assertEqual(metrics["repo_traffic_30d"]([]), (0, 0))

    def test_badge_uses_daily_observations_only(self):
        badge = metrics["render_repo_block"]("AI-SOC-Decision-Engine", [])
        self.assertEqual(badge.count("0 / last 30d"), 2)

    def test_rank_and_totals_use_only_recent_activity(self):
        today = datetime.datetime.now(datetime.timezone.utc).date()
        stale = (today - datetime.timedelta(days=31)).isoformat()
        hist = {"repos": {
            "Evidence-Driven-SOC-Platform": [{"date": today.isoformat(), "views": 3}],
            "more-traffic": [{"date": today.isoformat(), "views": 8}],
            "expired": [{"date": stale, "views": 900}],
        }}
        top = metrics["render_top_repo_block"](hist)
        self.assertLess(top.index("more-traffic"), top.index("Evidence-Driven"))
        self.assertNotIn("expired", top)
        self.assertIn("Total lab views: 11 / 30d", metrics["render_aggregate_block"](hist))

    def test_snapshot_preserves_daily_dates_and_historical_stars(self):
        update = runpy.run_path(str(scripts / "snapshot-metrics.py"))["update_repos"]
        history = {"repos": {"lab": [
            {"date": "2026-10-10", "stars": 3, "clones": 7},
            {"date": "2026-10-11", "clones": 4, "release_downloads": 2},
            {"date": "2026-10-12", "views": 90},
        ]}}
        responses = [
            b'{"views":[{"timestamp":"2026-10-10T00:00:00Z","count":9,"uniques":6}]}',
            OSError(), b'{"stargazers_count":5,"forks_count":1}', OSError(),
        ]
        with patch("subprocess.check_output", side_effect=responses):
            update(history, ["lab"], "2026-10-11")
        earlier, today = history["repos"]["lab"]
        self.assertEqual((earlier["stars"], earlier["views"], earlier["clones"]), (3, 9, 7))
        self.assertNotIn("views", today)
        self.assertEqual((today["stars"], today["clones"], today["release_downloads"]), (5, 4, 2))

    def check_responses(self, statuses, expected_calls):
        check = links["check_url"]
        results = [("https://example.com", code == 200, code, "") for code in statuses]
        with patch.dict(check.__globals__, _check_once=lambda url: results.pop(0)), patch("time.sleep"):
            result = check("https://example.com")
        self.assertEqual(len(statuses) - len(results), expected_calls)
        return result[1]

    def test_transient_timeout(self):
        self.assertTrue(self.check_responses(["TIMEOUT/ERR", 200], 2))

    def test_permanent_failure(self):
        self.assertFalse(self.check_responses([404], 1))
        self.assertFalse(self.check_responses([503, 503, 503], 3))


if __name__ == "__main__":
    unittest.main()
