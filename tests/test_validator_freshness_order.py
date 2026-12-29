import unittest

from scripts.validate_toobit_dataset import (
    INTERVAL_MS,
    prepare_asset,
    validate_latest_candle_freshness,
)


class FakeDatabase:
    def __init__(self, rows):
        self.rows = rows

    def recent_window(self, asset):
        return self.rows


class LatestCandleFreshnessTests(unittest.TestCase):
    def setUp(self):
        self.step = INTERVAL_MS["15m"]
        self.server_time_ms = 100 * self.step + 5 * 60_000
        self.latest_closed_open = 99 * self.step

    def test_fresh_latest_candle_returns_age_minutes(self):
        rows = [{"open_time_ms": self.latest_closed_open}]
        self.assertEqual(
            validate_latest_candle_freshness(rows, self.server_time_ms), 5.0
        )

    def test_stale_candle_is_reported_before_short_window_error(self):
        rows = [{"open_time_ms": self.latest_closed_open - self.step}]
        with self.assertRaisesRegex(ValueError, "latest completed candle age"):
            prepare_asset(
                FakeDatabase(rows), "TRX", self.server_time_ms, "TRX-SWAP-USDT"
            )

    def test_missing_latest_candle_has_clear_error(self):
        with self.assertRaisesRegex(ValueError, "latest completed candle is missing"):
            validate_latest_candle_freshness([], self.server_time_ms)


if __name__ == "__main__":
    unittest.main()
