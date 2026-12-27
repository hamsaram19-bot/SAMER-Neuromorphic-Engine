from __future__ import annotations

from scripts.collect_toobit_to_supabase import collect_asset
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


def test_bootstrap_paginates_two_months_and_persists_all_rows():
    step = INTERVAL_MS["15m"]
    server_time = 1_800_000_000_000
    last_closed = (server_time // step) * step - step
    first = last_closed - 5759 * step
    rows = [_row(first + i * step) for i in range(5760)]
    client = FakeToobit(rows)
    db = FakeSupabase()

    result = collect_asset(client, db, "BTC", server_time)

    assert result["status"] == "bootstrapped"
    assert result["appended_count"] == 5760
    assert result["coverage"] == "requested_window"
    assert len(db.inserted) == 5760
    assert len(client.calls) == 6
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



def test_existing_latest_1000_rows_are_backfilled_from_older_pages():
    step = INTERVAL_MS["15m"]
    server_time = 1_800_000_000_000
    last_closed = (server_time // step) * step - step
    first = last_closed - 5759 * step
    all_rows = [_row(first + i * step) for i in range(5760)]
    existing_earliest = first + 4760 * step
    client = FakeToobit(all_rows)
    db = FakeSupabase(latest=last_closed, earliest=existing_earliest)

    result = collect_asset(client, db, "BTC", server_time)

    assert result["status"] == "backfilled"
    assert result["appended_count"] == 4760
    assert result["coverage"] == "requested_window"
    assert len(client.calls) == 5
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
    assert result["historical_gap_candles"] == 4760
    assert db.inserted == []
