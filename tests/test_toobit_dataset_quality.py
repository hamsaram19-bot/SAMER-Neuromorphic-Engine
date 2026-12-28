from __future__ import annotations

import pytest

from samer.market.historical_data import INTERVAL_MS
from scripts.validate_toobit_dataset import (
    TARGET_CANDLES,
    last_closed_open_time,
    validate_asset_rows,
)


def _rows(first: int, count: int = TARGET_CANDLES) -> list[dict]:
    step = INTERVAL_MS["15m"]
    return [{
        "asset": "BTC",
        "symbol": "BTC-SWAP-USDT",
        "interval": "15m",
        "open_time_ms": first + i * step,
        "open": "100",
        "high": "102",
        "low": "99",
        "close": "101",
        "volume": "12",
        "quote_volume": "1212",
        "trades": 42,
    } for i in range(count)]


def test_last_closed_open_time_uses_exchange_15m_boundary():
    step = INTERVAL_MS["15m"]
    server_time = 1_800_000_000_000
    assert last_closed_open_time(server_time) == (server_time // step) * step - step


def test_exact_30_day_dataset_passes_quality_gate():
    step = INTERVAL_MS["15m"]
    last = 1_800_000_000_000 // step * step - step
    first = last - (TARGET_CANDLES - 1) * step
    report = validate_asset_rows(_rows(first), asset="BTC", expected_last_open_time_ms=last)
    assert len(report.candles) == TARGET_CANDLES
    assert report.gaps == ()
    assert report.first_open_time_ms == first
    assert report.last_open_time_ms == last


def test_incomplete_dataset_is_rejected():
    step = INTERVAL_MS["15m"]
    last = 1_800_000_000_000 // step * step - step
    first = last - (TARGET_CANDLES - 1) * step
    with pytest.raises(ValueError, match="expected 2880"):
        validate_asset_rows(_rows(first, TARGET_CANDLES - 1), asset="BTC", expected_last_open_time_ms=last)


def test_internal_gap_is_rejected():
    step = INTERVAL_MS["15m"]
    last = 1_800_000_000_000 // step * step - step
    first = last - (TARGET_CANDLES - 1) * step
    rows = _rows(first)
    del rows[100]
    rows.append({
        "asset": "BTC", "symbol": "BTC-SWAP-USDT", "interval": "15m",
        "open_time_ms": last + step, "open": "100", "high": "102", "low": "99",
        "close": "101", "volume": "12", "quote_volume": "1212", "trades": 42,
    })
    with pytest.raises(ValueError, match="internal gap"):
        validate_asset_rows(rows, asset="BTC", expected_last_open_time_ms=last)


def test_latest_candle_must_match_latest_closed_exchange_candle():
    step = INTERVAL_MS["15m"]
    last = 1_800_000_000_000 // step * step - step
    first = last - (TARGET_CANDLES - 1) * step
    with pytest.raises(ValueError, match="30-day window boundary"):
        validate_asset_rows(_rows(first), asset="BTC", expected_last_open_time_ms=last + step)


def test_invalid_ohlc_is_rejected():
    step = INTERVAL_MS["15m"]
    last = 1_800_000_000_000 // step * step - step
    first = last - (TARGET_CANDLES - 1) * step
    rows = _rows(first)
    rows[50]["high"] = "98"
    with pytest.raises(ValueError, match="inconsistent OHLC"):
        validate_asset_rows(rows, asset="BTC", expected_last_open_time_ms=last)


def test_recent_window_reads_latest_pages_then_restores_chronological_order():
    from scripts.validate_toobit_dataset import SupabaseReadOnly

    step = INTERVAL_MS["15m"]
    last = 1_800_000_000_000 // step * step - step
    first = last - (TARGET_CANDLES - 1) * step
    newest_first = list(reversed(_rows(first)))

    class FakeDatabase(SupabaseReadOnly):
        def __init__(self):
            self.calls = []

        def page(self, asset, start, end):
            self.calls.append((start, end))
            return newest_first[start:end + 1]

    db = FakeDatabase()
    rows = db.recent_window("BTC")
    assert len(rows) == TARGET_CANDLES
    assert rows[0]["open_time_ms"] == first
    assert rows[-1]["open_time_ms"] == last
    assert db.calls == [(0, 999), (1000, 1999), (2000, 2879)]


def test_database_symbol_must_match_active_contract_metadata():
    step = INTERVAL_MS["15m"]
    last = 1_800_000_000_000 // step * step - step
    first = last - (TARGET_CANDLES - 1) * step
    with pytest.raises(ValueError, match="does not match active Toobit"):
        validate_asset_rows(
            _rows(first), asset="BTC", expected_last_open_time_ms=last,
            expected_symbol="BTC-OTHER-USDT",
        )
