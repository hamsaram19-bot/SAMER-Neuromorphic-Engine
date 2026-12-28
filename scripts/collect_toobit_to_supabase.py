#!/usr/bin/env python3
"""Scheduled Toobit public OHLCV collector backed by Supabase Postgres.

No exchange credentials or order endpoints are used. Supabase service-role
credentials are read only from environment variables and never printed.
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from samer.exchange.toobit import ToobitReadOnlyClient
from samer.market.historical_data import INTERVAL_MS, validate_klines

ASSETS = ("BTC", "ETH", "SOL", "TRX", "XAU")
INTERVAL = "15m"
BOOTSTRAP_CANDLES = 2880  # 30 days at 15-minute intervals
PAGE_LIMIT = 1000
UPSERT_BATCH = 500
TABLE = "toobit_ohlcv"


class SupabaseREST:
    def __init__(self, url: str, key: str, timeout: int = 30):
        self.base = url.rstrip("/") + "/rest/v1/" + TABLE
        self.key = key
        self.timeout = timeout

    def request(self, method: str, query: str = "", payload=None):
        url = self.base + (("?" + query) if query else "")
        data = None if payload is None else json.dumps(payload, separators=(",", ":")).encode()
        req = Request(url, data=data, method=method, headers={
            "apikey": self.key,
            "Authorization": "Bearer " + self.key,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Prefer": "resolution=merge-duplicates,return=minimal",
        })
        try:
            with urlopen(req, timeout=self.timeout) as response:
                body = response.read()
                return json.loads(body.decode()) if body else None
        except HTTPError as exc:
            # Do not echo response bodies: they may contain infrastructure details.
            raise RuntimeError(f"Supabase REST request failed with HTTP {exc.code}") from None
        except (URLError, TimeoutError, json.JSONDecodeError):
            raise RuntimeError("Supabase REST request failed or returned invalid JSON") from None

    def latest_open_time(self, asset: str) -> int | None:
        query = urlencode({
            "select": "open_time_ms",
            "asset": f"eq.{asset}",
            "interval": f"eq.{INTERVAL}",
            "order": "open_time_ms.desc",
            "limit": "1",
        })
        rows = self.request("GET", query)
        if not isinstance(rows, list):
            raise RuntimeError("Supabase latest-candle query returned an invalid response")
        return int(rows[0]["open_time_ms"]) if rows else None

    def earliest_open_time(self, asset: str) -> int | None:
        query = urlencode({
            "select": "open_time_ms",
            "asset": f"eq.{asset}",
            "interval": f"eq.{INTERVAL}",
            "order": "open_time_ms.asc",
            "limit": "1",
        })
        rows = self.request("GET", query)
        if not isinstance(rows, list):
            raise RuntimeError("Supabase earliest-candle query returned an invalid response")
        return int(rows[0]["open_time_ms"]) if rows else None

    def upsert(self, rows: list[dict]) -> None:
        for start in range(0, len(rows), UPSERT_BATCH):
            self.request("POST", "on_conflict=asset,interval,open_time_ms", rows[start:start + UPSERT_BATCH])


def _db_rows(report, fetched_at: str) -> list[dict]:
    return [{
        "asset": c.asset, "symbol": c.symbol, "interval": c.interval,
        "open_time_ms": c.open_time_ms, "open": str(c.open), "high": str(c.high),
        "low": str(c.low), "close": str(c.close), "volume": str(c.volume),
        "quote_volume": str(c.quote_volume) if c.quote_volume is not None else None,
        "trades": c.trades, "fetched_at": fetched_at,
    } for c in report.candles]


def _fetch_backward_pages(client, asset: str, symbol: str, start: int, end: int) -> list:
    """Fetch the newest page first, moving endTime backward until start/retention."""
    step = INTERVAL_MS[INTERVAL]
    cursor_end = end
    pages = []
    while cursor_end >= start:
        page_rows = client.klines(
            asset, INTERVAL, start_time=start, end_time=cursor_end, limit=PAGE_LIMIT,
        )
        if not isinstance(page_rows, list):
            raise ValueError("Toobit returned an invalid candle page")
        filtered = [
            row for row in page_rows
            if isinstance(row, (list, tuple)) and row
            and start <= int(row[0]) <= cursor_end
        ]
        if not filtered:
            # The exchange may not retain the requested older history.
            break
        filtered.sort(key=lambda row: int(row[0]))
        page = validate_klines(filtered, asset=asset, symbol=symbol, interval=INTERVAL)
        if page.gaps:
            raise ValueError("Toobit page contains an internal candle gap")
        if page.last_open_time_ms != cursor_end:
            raise ValueError("Toobit page did not reach the requested end candle")
        pages.insert(0, filtered)
        if page.first_open_time_ms <= start:
            break
        if len(filtered) < PAGE_LIMIT:
            # A short contiguous page before the requested start indicates
            # the oldest history currently exposed by the exchange.
            break
        next_end = page.first_open_time_ms - step
        if next_end >= cursor_end:
            raise ValueError("Toobit backward pagination made no progress")
        cursor_end = next_end

    rows = [row for page in pages for row in page]
    if not rows:
        return []
    report = validate_klines(rows, asset=asset, symbol=symbol, interval=INTERVAL)
    if report.gaps or report.last_open_time_ms != end:
        raise ValueError("Toobit historical range is incomplete or contains gaps")
    return rows


def collect_asset(client, db: SupabaseREST, asset: str, server_time_ms: int) -> dict:
    contract = client.eligible_contracts().get(asset)
    symbol = contract.get("symbol") if isinstance(contract, dict) else None
    if not isinstance(symbol, str) or not symbol.endswith("-SWAP-USDT"):
        raise ValueError("active linear USDT-M contract metadata is required")
    step = INTERVAL_MS[INTERVAL]
    last_closed = (server_time_ms // step) * step - step
    previous = db.latest_open_time(asset)
    earliest = db.earliest_open_time(asset)
    target_start = max(0, last_closed - (BOOTSTRAP_CANDLES - 1) * step)

    if previous is None:
        rows = _fetch_backward_pages(client, asset, symbol, target_start, last_closed)
        if not rows:
            raise ValueError("Toobit returned no candles for the requested bootstrap range")
        report = validate_klines(rows, asset=asset, symbol=symbol, interval=INTERVAL)
        fetched_at = datetime.now(timezone.utc).isoformat()
        records = _db_rows(report, fetched_at)
        db.upsert(records)
        return {
            "status": "bootstrapped",
            "asset": asset,
            "symbol": symbol,
            "appended_count": len(records),
            "first_open_time_ms": report.first_open_time_ms,
            "last_open_time_ms": report.last_open_time_ms,
            "coverage": "exchange_retention_limited" if report.first_open_time_ms > target_start else "requested_window",
        }

    # Backfill older candles before the current database floor. This is safe
    # because the primary key makes the operation idempotent. Do not return
    # here: the same run must also catch up any newly closed candles.
    backfilled_count = 0
    backfill_coverage = None
    if earliest is not None and earliest > target_start:
        backfill_end = earliest - step
        backfill = _fetch_backward_pages(client, asset, symbol, target_start, backfill_end)
        if backfill:
            report = validate_klines(backfill, asset=asset, symbol=symbol, interval=INTERVAL)
            if report.last_open_time_ms != backfill_end:
                raise ValueError("historical backfill does not join the existing database range")
            db.upsert(_db_rows(report, datetime.now(timezone.utc).isoformat()))
            backfilled_count = len(report.candles)
            backfill_coverage = (
                "requested_window" if report.first_open_time_ms == target_start
                else "exchange_retention_limited"
            )
        # If no older candles are exposed, continue normal live collection.

    start = previous + step
    if start > last_closed:
        return {
            "status": "backfilled" if backfilled_count else "up_to_date",
            "asset": asset,
            "appended_count": backfilled_count,
            "backfilled_count": backfilled_count,
            "incremental_count": 0,
            "last_open_time_ms": previous,
            "coverage": backfill_coverage or (
                "exchange_retention_limited"
                if earliest is not None and earliest > target_start
                else "requested_window"
            ),
            "historical_gap_candles": max(0, (earliest - target_start) // step) if earliest is not None else 0,
        }
    expected = (last_closed - start) // step + 1
    if expected > PAGE_LIMIT:
        raise ValueError("incremental catch-up exceeds one safe API page; recover gap manually")
    page_rows = client.klines(asset, INTERVAL, start_time=start,
                              end_time=last_closed, limit=PAGE_LIMIT)
    if not isinstance(page_rows, list) or not page_rows:
        raise ValueError("Toobit returned no candles for a non-empty incremental range")
    filtered = [row for row in page_rows if isinstance(row, (list, tuple)) and row
                and start <= int(row[0]) <= last_closed]
    filtered.sort(key=lambda row: int(row[0]))
    report = validate_klines(filtered, asset=asset, symbol=symbol, interval=INTERVAL)
    if report.gaps or report.first_open_time_ms != start or report.last_open_time_ms != last_closed or len(report.candles) != expected:
        raise ValueError("incremental candle range is incomplete or contains gaps")
    records = _db_rows(report, datetime.now(timezone.utc).isoformat())
    db.upsert(records)
    incremental_count = len(records)
    total_appended = backfilled_count + incremental_count
    return {
        "status": "backfilled_and_appended" if backfilled_count else "appended",
        "asset": asset,
        "symbol": symbol,
        "appended_count": total_appended,
        "backfilled_count": backfilled_count,
        "incremental_count": incremental_count,
        "first_open_time_ms": (
            target_start if backfilled_count and backfill_coverage == "requested_window"
            else report.first_open_time_ms
        ),
        "last_open_time_ms": report.last_open_time_ms,
        "coverage": backfill_coverage or (
            "requested_window"
            if earliest is not None and earliest <= target_start
            else "exchange_retention_limited"
        ),
    }


def main() -> int:
    url = os.environ.get("SUPABASE_URL", "").strip()
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not url.startswith("https://") or not key:
        raise SystemExit("Missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY GitHub secret")
    db = SupabaseREST(url, key)
    client = ToobitReadOnlyClient(timeout=20)
    server_time = client.server_time()
    summary = {"source": "Toobit public USDT-M klines", "interval": INTERVAL,
               "server_time_ms": server_time, "credentials_used_for_exchange": False,
               "orders_submitted": False, "assets": {}}
    failures = 0
    for asset in ASSETS:
        try:
            summary["assets"][asset] = collect_asset(client, db, asset, server_time)
        except Exception as exc:
            failures += 1
            summary["assets"][asset] = {
                "status": "failed", "error_type": type(exc).__name__, "message": str(exc)[:240],
            }
    summary["finished_at"] = datetime.now(timezone.utc).isoformat()
    summary["status"] = "completed" if failures == 0 else "partial_failure"
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
