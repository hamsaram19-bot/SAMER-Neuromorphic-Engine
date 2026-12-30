import unittest
from datetime import datetime, timedelta, timezone

from scripts.monitor_toobit_collectors import MAX_AGE_MINUTES, assess_run, build_report


class CollectorWatchdogTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)

    def run_record(self, *, minutes_ago=10, status="completed", conclusion="success"):
        created = self.now - timedelta(minutes=minutes_ago)
        return {
            "id": 123,
            "created_at": created.isoformat().replace("+00:00", "Z"),
            "status": status,
            "conclusion": conclusion,
            "html_url": "https://github.com/example/repo/actions/runs/123",
        }

    def test_watchdog_threshold_matches_five_minute_cadence(self):
        self.assertEqual(MAX_AGE_MINUTES, 20)

    def test_recent_success_is_healthy(self):
        result = assess_run("collector", self.run_record(), self.now)
        self.assertEqual(result["state"], "healthy")

    def test_missing_run_is_reported(self):
        result = assess_run("collector", None, self.now)
        self.assertEqual(result["state"], "missing")

    def test_success_older_than_twenty_minutes_is_stale(self):
        result = assess_run("collector", self.run_record(minutes_ago=21), self.now)
        self.assertEqual(result["state"], "stale")

    def test_success_exactly_at_threshold_is_healthy(self):
        result = assess_run("collector", self.run_record(minutes_ago=20), self.now)
        self.assertEqual(result["state"], "healthy")

    def test_failed_run_is_reported_immediately(self):
        result = assess_run(
            "collector",
            self.run_record(minutes_ago=2, conclusion="failure"),
            self.now,
        )
        self.assertEqual(result["state"], "failed")

    def test_recent_in_progress_run_is_healthy_during_grace_window(self):
        result = assess_run(
            "collector",
            self.run_record(minutes_ago=19, status="in_progress", conclusion=None),
            self.now,
        )
        self.assertEqual(result["state"], "healthy")

    def test_report_contains_collector_status_and_recovery_behavior(self):
        item = assess_run("collector", None, self.now)
        report = build_report([item], self.now)
        self.assertIn("collector", report)
        self.assertIn("missing", report)
        self.assertIn("three times", report)
        self.assertIn("best-effort", report)


if __name__ == "__main__":
    unittest.main()
