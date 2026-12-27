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
BOOTSTRAP_CANDLES = 5760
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


def collect_asset(client, db: SupabaseREST, asset: str, server_time_ms: int) -> dict:
    contract = client.eligible_contracts().get(asset)
    symbol = contract.get("symbol") if isinstance(contract, dict) else None
    if not isinstance(symbol, str) or not symbol.endswith("-SWAP-USDT"):
        raise ValueError("active linear USDT-M contract metadata is required")
    step = INTERVAL_MS[INTERVAL]
    last_closed = (server_time_ms // step) * step - step
    previous = db.latest_open_time(asset)
    bootstrap = previous is None
    start = max(0, last_closed - (BOOTSTRAP_CANDLES - 1) * step) if bootstrap else previous + step
    if start > last_closed:
        return {"status": "up_to_date", "asset": asset, "appended_count": 0,
                "last_open_time_ms": previous}

    expected = (last_closed - start) // step + 1
    if not bootstrap and expected > PAGE_LIMIT:
        raise ValueError("incremental catch-up exceeds one safe API page; recover gap manually")
    cursor = start
    all_rows = []
    first_page = True
    while cursor <= last_closed:
        page_rows = client.klines(asset, INTERVAL, start_time=cursor,
                                  end_time=last_closed, limit=PAGE_LIMIT)
        if not isinstance(page_rows, list) or not page_rows:
            raise ValueError("Toobit returned no candles for a non-empty range")
        filtered = [row for row in page_rows if isinstance(row, (list, tuple)) and row
                    and cursor <= int(row[0]) <= last_closed]
        if not filtered:
            raise ValueError("Toobit pagination made no forward progress")
        page = validate_klines(filtered, asset=asset, symbol=symbol, interval=INTERVAL)
        if page.gaps:
            raise ValueError("Toobit page contains an internal candle gap")
        if not first_page and page.first_open_time_ms != cursor:
            raise ValueError("Toobit pages are not contiguous")
        first_page = False
        all_rows.extend(filtered)
        page_last = page.last_open_time_ms
        if page_last == last_closed:
            break
        if len(filtered) < PAGE_LIMIT or page_last < cursor:
            raise ValueError("Toobit pagination stopped before latest closed candle")
        cursor = page_last + step

    report = validate_klines(all_rows, asset=asset, symbol=symbol, interval=INTERVAL)
    if report.gaps or report.last_open_time_ms != last_closed:
        raise ValueError("Toobit candle range is incomplete or contains gaps")
    if not bootstrap and (report.first_open_time_ms != start or len(report.candles) != expected):
        raise ValueError("incremental candle range does not exactly continue database history")
    fetched_at = datetime.now(timezone.utc).isoformat()
    records = _db_rows(report, fetched_at)
    db.upsert(records)
    return {
        "status": "bootstrapped" if bootstrap else "appended",
        "asset": asset, "symbol": symbol, "appended_count": len(records),
        "first_open_time_ms": report.first_open_time_ms,
        "last_open_time_ms": report.last_open_time_ms,
        "coverage": "exchange_retention_limited" if bootstrap and len(records) < BOOTSTRAP_CANDLES else "requested_window",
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
