#!/usr/bin/env python3
"""Collect public Toobit funding settlements with aligned historical mark prices."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from samer.exchange.toobit import ToobitAPIError, ToobitReadOnlyClient

ASSETS = ("BTC", "ETH", "SOL", "TRX", "XAU")
MARK_INTERVAL = "1h"
MARK_INTERVAL_MS = 60 * 60 * 1000


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def decimal_value(value, field: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f"invalid {field}") from None
    if not result.is_finite():
        raise ValueError(f"non-finite {field}")
    return result


def collect_asset(client: ToobitReadOnlyClient, asset: str, start_ms: int,
                  end_ms: int, output: Path) -> dict:
    contracts = client.eligible_contracts()
    contract = contracts.get(asset)
    if not contract:
        raise ToobitAPIError(f"no active linear USDT-M contract for {asset}")
    symbol = contract["symbol"]

    records = []
    cursor = None
    seen_ids = set()
    for _ in range(20):
        page = client.funding_rate_history(asset, from_id=cursor, limit=1000)
        if not page:
            break
        ids = []
        for row in page:
            record_id = int(row["id"])
            ids.append(record_id)
            if record_id in seen_ids:
                raise ValueError("duplicate funding record ID across pagination")
            seen_ids.add(record_id)
            settle_time = int(row["settleTime"])
            if start_ms <= settle_time <= end_ms:
                rate = decimal_value(row["settleRate"], "settleRate")
                funding_type = int(row["fundingType"])
                if funding_type not in (0, 1):
                    raise ValueError("unsupported Toobit funding type")
                records.append({
                    "id": str(record_id),
                    "symbol": symbol,
                    "timestamp_ms": settle_time,
                    "rate": str(rate),
                    "period": str(row["period"]),
                    "funding_type": funding_type,
                })
        if len(page) < 1000:
            break
        next_cursor = min(ids)
        if cursor is not None and next_cursor >= cursor:
            raise ValueError("funding history pagination cursor did not move backwards")
        cursor = next_cursor
    else:
        raise ValueError("funding history pagination safety limit reached")

    if not records:
        raise ValueError(f"no Toobit funding settlements returned for {asset} in requested range")

    required_settlements = [row["timestamp_ms"] for row in records]
    if any(timestamp % MARK_INTERVAL_MS for timestamp in required_settlements):
        raise ValueError("funding settlement timestamps are not aligned to hourly mark-price bars")
    mark_start = min(required_settlements)
    mark_end = max(required_settlements)
    mark_by_time = {}
    cursor_end = mark_end
    for _ in range(10):
        mark_rows = client.mark_price_klines(
            asset, MARK_INTERVAL, from_time=mark_start, to_time=cursor_end, limit=2000,
        )
        if not mark_rows:
            break
        page_times = []
        page_rows = []
        for row in mark_rows:
            if row.get("symbol") != symbol:
                raise ValueError("mark-price row symbol mismatch")
            timestamp = int(row["time"])
            if timestamp < mark_start or timestamp > cursor_end:
                continue
            if timestamp % MARK_INTERVAL_MS:
                raise ValueError("mark-price timestamp is not aligned to the requested 1h interval")
            mark_open = decimal_value(row["open"], "mark-price open")
            if mark_open <= 0:
                raise ValueError("mark price must be positive")
            page_times.append(timestamp)
            page_rows.append((timestamp, mark_open))
        if not page_times:
            raise ValueError("mark-price pagination returned no rows within the requested cursor")
        for timestamp, mark_open in page_rows:
            if timestamp in mark_by_time:
                raise ValueError("duplicate mark-price candle timestamp")
            mark_by_time[timestamp] = mark_open
        oldest = min(page_times)
        if oldest <= mark_start:
            break
        next_end = oldest - MARK_INTERVAL_MS
        if next_end >= cursor_end:
            raise ValueError("mark-price pagination made no backward progress")
        cursor_end = next_end
    else:
        raise ValueError("mark-price pagination safety limit reached")
    if not mark_by_time or min(mark_by_time) > mark_start:
        raise ValueError("mark-price history does not cover the requested start cursor")

    normalized = []
    unmatched = []
    for row in sorted(records, key=lambda x: (x["timestamp_ms"], int(x["id"]))):
        mark = mark_by_time.get(row["timestamp_ms"])
        if mark is None:
            unmatched.append(row["id"])
            continue
        normalized.append({
            **row,
            "mark_price": str(mark),
        })
    if unmatched:
        raise ValueError(
            f"{len(unmatched)} funding settlements have no exact 1h mark-price candle; "
            "no nearest-price substitution was made"
        )

    raw = "".join(
        json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n"
        for row in normalized
    ).encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()
    output.mkdir(parents=True, exist_ok=True)
    data_path = output / f"{asset.lower()}_funding.jsonl"
    manifest_path = Path(str(data_path) + ".manifest.json")
    if data_path.exists() or manifest_path.exists():
        raise FileExistsError(f"refusing to overwrite existing funding archive for {asset}")
    data_path.write_bytes(raw)
    manifest = {
        "schema_version": 1,
        "source": "toobit_public_historyFundingRate_plus_markPrice_klines",
        "asset": asset,
        "symbol": symbol,
        "start_time_ms": start_ms,
        "end_time_ms": end_ms,
        "record_count": len(normalized),
        "unique_settlement_count": len({x["timestamp_ms"] for x in normalized}),
        "funding_types": {
            str(kind): sum(1 for x in normalized if x["funding_type"] == kind)
            for kind in (0, 1)
        },
        "periods": sorted({x["period"] for x in normalized}),
        "mark_price_interval": MARK_INTERVAL,
        "mark_price_match": "exact timestamp match; 1h candle open",
        "sha256": digest,
        "credentials_used": False,
        "orders_submitted": False,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lookback-days", type=int, default=180)
    parser.add_argument("--assets", default=",".join(ASSETS))
    parser.add_argument("--output", type=Path, default=Path("artifacts/toobit_funding_history"))
    args = parser.parse_args()
    if not 1 <= args.lookback_days <= 365:
        parser.error("lookback-days must be between 1 and 365")
    assets = tuple(x.strip().upper() for x in args.assets.split(",") if x.strip())
    if not assets or len(set(assets)) != len(assets) or any(x not in ASSETS for x in assets):
        parser.error("assets must be a unique comma-separated subset of " + ",".join(ASSETS))
    end_ms = int(time.time() * 1000)
    start_ms = end_ms - args.lookback_days * 86_400_000
    client = ToobitReadOnlyClient(timeout=15)
    summary = {
        "status": "success",
        "source": "Toobit public funding history + public mark-price candles",
        "lookback_days": args.lookback_days,
        "capture_started_at": utc_now(),
        "credentials_used": False,
        "orders_submitted": False,
        "assets": {},
    }
    errors = []
    for asset in assets:
        try:
            summary["assets"][asset] = collect_asset(
                client, asset, start_ms, end_ms, args.output,
            )
        except Exception as exc:
            errors.append({"asset": asset, "error_type": type(exc).__name__, "message": str(exc)})
    summary["capture_finished_at"] = utc_now()
    summary["errors"] = errors
    summary["status"] = "success" if not errors and len(summary["assets"]) == len(assets) else "partial_or_failed"
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "collection-summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8",
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if summary["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
