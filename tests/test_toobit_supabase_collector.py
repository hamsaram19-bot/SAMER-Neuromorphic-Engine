from __future__ import annotations

from scripts.collect_toobit_to_supabase import BOOTSTRAP_CANDLES, collect_asset
from samer.market.historical_data import INTERVAL_MS


class FakeToobit:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def eligible_contracts(self):
        return {"BTC": {"symbol": "BTC-SWAP-USDT"}}

    def klines(self, asset, interval, *, start_time=None, end_time=None, limit=1000):
        self.calls.append((start_time, end_time, limit))
        selected = [r for r in self.rows if start_time <= r[0] <= end_time]
        return sorted(selected, key=lambda row: row[0])[-limit:]


class FakeSupabase:
    def __init__(self, latest=None, earliest=None):
        self.latest = latest
        self.earliest = earliest
        self.inserted = []

    def latest_open_time(self, asset):
        return self.latest

    def earliest_open_time(self, asset):
        return self.earliest

    def upsert(self, rows):
        self.inserted.extend(rows)
        if rows:
            times = [int(row["open_time_ms"]) for row in rows]
            self.latest = max(times) if self.latest is None else max(self.latest, max(times))
            self.earliest = min(times) if self.earliest is None else min(self.earliest, min(times))


def _row(ts):
    return [ts, "100", "102", "99", "101", "12", "0", "1212", "42"]


def test_bootstrap_paginates_30_days_and_persists_all_rows():
    assert BOOTSTRAP_CANDLES == 30 * 24 * 4
    step = INTERVAL_MS["15m"]
    server_time = 1_800_000_000_000
    last_closed = (server_time // step) * step - step
    first = last_closed - (BOOTSTRAP_CANDLES - 1) * step
    rows = [_row(first + i * step) for i in range(BOOTSTRAP_CANDLES)]
    client = FakeToobit(rows)
    db = FakeSupabase()

    result = collect_asset(client, db, "BTC", server_time)

    assert result["status"] == "bootstrapped"
    assert result["appended_count"] == BOOTSTRAP_CANDLES
    assert result["coverage"] == "requested_window"
    assert len(db.inserted) == BOOTSTRAP_CANDLES
    assert len(client.calls) == 3
    assert db.latest == last_closed


def test_incremental_run_only_fetches_new_closed_candle():
    step = INTERVAL_MS["15m"]
    server_time = 1_800_000_000_000
    last_closed = (server_time // step) * step - step
    client = FakeToobit([_row(last_closed)])
    db = FakeSupabase(latest=last_closed - step)

    result = collect_asset(client, db, "BTC", server_time)

    assert result["status"] == "appended"
    assert result["appended_count"] == 1
    assert len(client.calls) == 1
    assert client.calls[0][0] == last_closed
    assert db.latest == last_closed


def test_existing_latest_1000_rows_are_backfilled_to_30_day_window():
    step = INTERVAL_MS["15m"]
    server_time = 1_800_000_000_000
    last_closed = (server_time // step) * step - step
    first = last_closed - (BOOTSTRAP_CANDLES - 1) * step
    all_rows = [_row(first + i * step) for i in range(BOOTSTRAP_CANDLES)]
    existing_earliest = first + 1880 * step
    client = FakeToobit(all_rows)
    db = FakeSupabase(latest=last_closed, earliest=existing_earliest)

    result = collect_asset(client, db, "BTC", server_time)

    assert result["status"] == "backfilled"
    assert result["appended_count"] == 1880
    assert result["backfilled_count"] == 1880
    assert result["incremental_count"] == 0
    assert result["coverage"] == "requested_window"
    assert len(client.calls) == 2
    assert db.earliest == first
    assert db.latest == last_closed


def test_backfill_also_appends_newly_closed_candle_in_same_run():
    step = INTERVAL_MS["15m"]
    server_time = 1_800_000_000_000
    last_closed = (server_time // step) * step - step
    first = last_closed - (BOOTSTRAP_CANDLES - 1) * step
    all_rows = [_row(first + i * step) for i in range(BOOTSTRAP_CANDLES)]
    existing_earliest = first + 1880 * step
    client = FakeToobit(all_rows)
    db = FakeSupabase(latest=last_closed - step, earliest=existing_earliest)

    result = collect_asset(client, db, "BTC", server_time)

    assert result["status"] == "backfilled_and_appended"
    assert result["backfilled_count"] == 1880
    assert result["incremental_count"] == 1
    assert result["appended_count"] == 1881
    assert len(client.calls) == 3
    assert db.earliest == first
    assert db.latest == last_closed


def test_existing_rows_report_exchange_retention_limit_when_no_older_data():
    step = INTERVAL_MS["15m"]
    server_time = 1_800_000_000_000
    last_closed = (server_time // step) * step - step
    first_available = last_closed - 999 * step
    client = FakeToobit([_row(first_available + i * step) for i in range(1000)])
    db = FakeSupabase(latest=last_closed, earliest=first_available)

    result = collect_asset(client, db, "BTC", server_time)

    assert result["status"] == "up_to_date"
    assert result["coverage"] == "exchange_retention_limited"
    assert result["historical_gap_candles"] == 1880
    assert db.inserted == []
