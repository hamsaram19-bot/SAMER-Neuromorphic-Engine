"""Crash-safe incremental append-only archive for Toobit public OHLCV."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Protocol

from samer.market.historical_data import INTERVAL_MS, validate_klines


class IncrementalKlineClient(Protocol):
    def klines(self, asset: str, interval: str, *, start_time: int | None = None,
               end_time: int | None = None, limit: int = 1000): ...
    def eligible_contracts(self) -> dict: ...


def _atomic_bytes(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _read_archive(base: Path, asset: str, interval: str):
    manifest_path = base.parent / f"{base.name}.manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        filename = manifest["data_file"]
        if not isinstance(filename, str) or Path(filename).name != filename:
            raise ValueError("unsafe archive data filename")
        raw = (base.parent / filename).read_bytes()
    except (OSError, KeyError, TypeError, json.JSONDecodeError):
        raise ValueError("incremental archive or manifest is unavailable/invalid") from None
    if manifest.get("source") != "toobit_public_usdtm_klines_incremental":
        raise ValueError("archive source is not the incremental Toobit public feed")
    if manifest.get("asset") != asset or manifest.get("interval") != interval:
        raise ValueError("incremental archive asset or interval mismatch")
    if hashlib.sha256(raw).hexdigest() != manifest.get("sha256"):
        raise ValueError("incremental archive SHA-256 mismatch")
    rows = []
    try:
        for line in raw.decode("utf-8").splitlines():
            item = json.loads(line)
            if not isinstance(item, dict):
                raise ValueError("archive row must be an object")
            if item.get("asset") != asset or item.get("interval") != interval or item.get("symbol") != manifest.get("symbol"):
                raise ValueError("archive row metadata mismatch")
            rows.append([
                item["open_time_ms"], item["open"], item["high"], item["low"],
                item["close"], item["volume"], None, item.get("quote_volume"), item.get("trades"),
            ])
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError):
        raise ValueError("incremental archive contains malformed rows") from None
    report = validate_klines(rows, asset=asset, symbol=manifest["symbol"], interval=interval)
    if report.gaps or len(report.candles) != manifest.get("candle_count"):
        raise ValueError("incremental archive must be contiguous and match its manifest count")
    if report.first_open_time_ms != manifest.get("first_open_time_ms") or report.last_open_time_ms != manifest.get("last_open_time_ms"):
        raise ValueError("incremental archive time bounds do not match manifest")
    return manifest, report.candles


def update_toobit_incremental_archive(
    client: IncrementalKlineClient, *, asset: str, interval: str,
    archive_base: str | Path, retrieved_at_ms: int,
    bootstrap_candles: int = 5760, page_limit: int = 1000,
) -> dict[str, object]:
    """Bootstrap once, then append only newly closed candles.

    Data generations are immutable and content-addressed. The manifest is
    atomically replaced last, so a crash cannot make the previous generation
    unreadable. Gaps and catch-up ranges larger than one page fail closed.
    """
    if interval not in INTERVAL_MS:
        raise ValueError("unsupported fixed-duration interval")
    if not isinstance(bootstrap_candles, int) or bootstrap_candles < 2:
        raise ValueError("bootstrap_candles must be at least two")
    if not isinstance(page_limit, int) or not 1 <= page_limit <= 1000:
        raise ValueError("page_limit must be between 1 and 1000")
    if retrieved_at_ms < 0:
        raise ValueError("retrieved_at_ms must be non-negative")
    contracts = client.eligible_contracts()
    contract = contracts.get(asset, {}) if isinstance(contracts, dict) else {}
    symbol = contract.get("symbol")
    if not isinstance(symbol, str) or not symbol.endswith("-SWAP-USDT"):
        raise ValueError("active linear USDT-M contract metadata is required")

    step = INTERVAL_MS[interval]
    last_closed = (retrieved_at_ms // step) * step - step
    if last_closed < 0:
        raise ValueError("exchange time is too early for a closed candle")
    base = Path(archive_base)
    manifest_path = base.parent / f"{base.name}.manifest.json"
    if manifest_path.exists():
        manifest, previous = _read_archive(base, asset, interval)
        if manifest.get("symbol") != symbol:
            raise ValueError("active Toobit contract symbol changed; start a new archive")
        next_start = previous[-1].open_time_ms + step
        if next_start > last_closed:
            return {"status": "up_to_date", "asset": asset,
                    "candle_count": len(previous), "last_open_time_ms": previous[-1].open_time_ms,
                    "appended_count": 0}
        expected_new = (last_closed - next_start) // step + 1
        if expected_new > page_limit:
            raise ValueError("incremental catch-up exceeds one safe API page; recover the gap before appending")
        rows = client.klines(asset, interval, start_time=next_start,
                             end_time=last_closed, limit=page_limit)
        if not isinstance(rows, list) or not rows:
            raise ValueError("no incremental candles returned for a non-empty catch-up range")
        filtered = [row for row in rows if isinstance(row, (list, tuple)) and row
                    and next_start <= int(row[0]) <= last_closed]
        if len(filtered) != expected_new:
            raise ValueError("incremental response does not cover every expected candle")
        added = validate_klines(filtered, asset=asset, symbol=symbol, interval=interval)
        if added.gaps or added.first_open_time_ms != next_start or added.last_open_time_ms != last_closed:
            raise ValueError("incremental candles are not an exact contiguous continuation")
        all_candles = tuple(previous) + tuple(added.candles)
        requested_start = manifest.get("requested_start_time_ms", previous[0].open_time_ms)
        appended_count = len(added.candles)
        bootstrap_status = manifest.get("bootstrap_status", "existing_archive")
    else:
        requested_start = max(0, last_closed - (bootstrap_candles - 1) * step)
        cursor = requested_start
        bootstrap_rows = []
        first_page = True
        while cursor <= last_closed:
            rows = client.klines(asset, interval, start_time=cursor,
                                 end_time=last_closed, limit=page_limit)
            if not isinstance(rows, list) or not rows:
                raise ValueError("bootstrap pagination returned no candles before the latest closed candle")
            filtered = [row for row in rows if isinstance(row, (list, tuple)) and row
                        and cursor <= int(row[0]) <= last_closed]
            if not filtered:
                raise ValueError("bootstrap pagination made no forward progress")
            page = validate_klines(filtered, asset=asset, symbol=symbol, interval=interval)
            if page.gaps:
                raise ValueError("bootstrap page contains an internal candle gap")
            if first_page:
                # Exchange retention may begin after the requested two-month start.
                first_page = False
            elif page.first_open_time_ms != cursor:
                raise ValueError("bootstrap pagination is not contiguous across pages")
            bootstrap_rows.extend(filtered)
            page_last = page.last_open_time_ms
            if page_last == last_closed:
                break
            if page_last < cursor or len(filtered) < page_limit:
                raise ValueError("bootstrap pagination stopped before the latest closed candle")
            cursor = page_last + step
        initial = validate_klines(bootstrap_rows, asset=asset, symbol=symbol, interval=interval)
        if initial.gaps or initial.last_open_time_ms != last_closed:
            raise ValueError("bootstrap must end at the latest closed candle with no internal gaps")
        all_candles = initial.candles
        appended_count = len(all_candles)
        bootstrap_status = "complete_requested_window" if initial.first_open_time_ms == requested_start else "exchange_retention_limited_contiguous_window"

    # Existing rows were validated on load; validate the combined generation too.
    combined_rows = [[c.open_time_ms, str(c.open), str(c.high), str(c.low),
                      str(c.close), str(c.volume), None,
                      str(c.quote_volume) if c.quote_volume is not None else None, c.trades]
                     for c in all_candles]
    combined = validate_klines(combined_rows, asset=asset, symbol=symbol, interval=interval)
    if combined.gaps:
        raise ValueError("combined incremental archive contains a gap")

    lines = []
    for c in combined.candles:
        item = {"asset": c.asset, "symbol": c.symbol, "interval": c.interval,
                "open_time_ms": c.open_time_ms, "open": str(c.open), "high": str(c.high),
                "low": str(c.low), "close": str(c.close), "volume": str(c.volume),
                "quote_volume": str(c.quote_volume) if c.quote_volume is not None else None,
                "trades": c.trades}
        lines.append(json.dumps(item, sort_keys=True, separators=(",", ":")))
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()
    data_name = f"{base.name}.{digest[:20]}.jsonl"
    data_path = base.parent / data_name
    if not data_path.exists():
        _atomic_bytes(data_path, payload)
    expected_total = (last_closed - requested_start) // step + 1
    manifest = {
        "schema_version": 1, "source": "toobit_public_usdtm_klines_incremental",
        "asset": asset, "symbol": symbol, "interval": interval,
        "retrieved_at_ms": retrieved_at_ms,
        "requested_start_time_ms": requested_start, "requested_end_time_ms": last_closed,
        "first_open_time_ms": combined.first_open_time_ms,
        "last_open_time_ms": combined.last_open_time_ms,
        "candle_count": len(combined.candles), "appended_count": appended_count,
        "expected_candle_count": expected_total,
        "missing_candle_count": max(0, expected_total - len(combined.candles)),
        "coverage_ppm": min(1_000_000, len(combined.candles) * 1_000_000 // expected_total),
        "gaps": [], "sha256": digest, "data_file": data_name,
        "bootstrap_status": bootstrap_status,
        "history_is_complete_since_requested_start": combined.first_open_time_ms == requested_start,
        "persistence_requirement": "run against a durable persistent volume; ephemeral CI files do not accumulate",
    }
    manifest_payload = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode("utf-8")
    _atomic_bytes(manifest_path, manifest_payload)
    return {"status": "bootstrapped" if appended_count == len(combined.candles) else "appended",
            **manifest}
