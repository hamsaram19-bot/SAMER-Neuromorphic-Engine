from datetime import datetime, timezone

from scripts.collect_historical_dataset import subtract_calendar_months


def test_calendar_month_subtraction_handles_shorter_months():
    source = int(datetime(2026, 8, 31, 12, 0, tzinfo=timezone.utc).timestamp() * 1000)
    result = datetime.fromtimestamp(subtract_calendar_months(source, 6) / 1000, tz=timezone.utc)
    assert result == datetime(2026, 2, 28, 12, 0, tzinfo=timezone.utc)


def test_calendar_month_subtraction_preserves_utc_time():
    source = int(datetime(2026, 12, 28, 15, 45, tzinfo=timezone.utc).timestamp() * 1000)
    result = datetime.fromtimestamp(subtract_calendar_months(source, 6) / 1000, tz=timezone.utc)
    assert result == datetime(2026, 6, 28, 15, 45, tzinfo=timezone.utc)
