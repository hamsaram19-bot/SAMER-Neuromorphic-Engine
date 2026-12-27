"""Deterministic, atomic archive for validated historical market candles."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Iterable

from samer.market.historical_data import DataQualityReport, INTERVAL_MS


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
        try:
            dir_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def archive_report(
    report: DataQualityReport, destination: str | Path, *, source: str,
    retrieved_at_ms: int, requested_start_time_ms: int | None = None,
    requested_end_time_ms: int | None = None,
    source_metadata: dict[str, object] | None = None,
) -> dict[str, object]:
    """Atomically write validated candles and a provenance/checksum manifest.

    Existing archives are never overwritten. The caller must choose a new
    destination for a distinct retrieval; deterministic bytes make identical
    data easy to compare and audit.
    """
    if not source or not isinstance(source, str):
        raise ValueError("source provenance is required")
    if source_metadata is not None and (
        not isinstance(source_metadata, dict)
        or any(not isinstance(key, str) or not key for key in source_metadata)
    ):
        raise ValueError("source_metadata must be a string-keyed object")
    if retrieved_at_ms < 0:
        raise ValueError("retrieval timestamp must be non-negative")
    if (requested_start_time_ms is None) != (requested_end_time_ms is None):
        raise ValueError("both requested range endpoints must be supplied together")
    if requested_start_time_ms is not None and (
        requested_start_time_ms < 0 or requested_end_time_ms < requested_start_time_ms
    ):
        raise ValueError("invalid requested archive range")
    if requested_start_time_ms is not None:
        step = INTERVAL_MS.get(report.interval)
        if step is None or requested_start_time_ms % step or requested_end_time_ms % step:
            raise ValueError("requested archive range must align to the candle interval")
    root = Path(destination)
    data_path = root.with_suffix(".jsonl")
    manifest_path = root.with_suffix(".manifest.json")
    if data_path.exists() or manifest_path.exists():
        raise FileExistsError("refusing to overwrite an existing dataset archive")

    lines = []
    for candle in report.candles:
        item = {
            "asset": candle.asset, "symbol": candle.symbol,
            "interval": candle.interval, "open_time_ms": candle.open_time_ms,
            "open": str(candle.open), "high": str(candle.high),
            "low": str(candle.low), "close": str(candle.close),
            "volume": str(candle.volume),
            "quote_volume": str(candle.quote_volume) if candle.quote_volume is not None else None,
            "trades": candle.trades,
        }
        lines.append(json.dumps(item, sort_keys=True, separators=(",", ":")))
    data = ("\n".join(lines) + "\n").encode("utf-8")
    digest = hashlib.sha256(data).hexdigest()
    expected_count = None
    missing_count = None
    coverage_ppm = None
    if requested_start_time_ms is not None:
        step = INTERVAL_MS[report.interval]
        expected_count = (requested_end_time_ms - requested_start_time_ms) // step + 1
        missing_count = max(0, expected_count - len(report.candles))
        coverage_ppm = min(1_000_000, len(report.candles) * 1_000_000 // expected_count)
    manifest = {
        "schema_version": 1, "source": source,
        "retrieved_at_ms": retrieved_at_ms,
        "asset": report.asset, "symbol": report.symbol,
        "interval": report.interval,
        "first_open_time_ms": report.first_open_time_ms,
        "last_open_time_ms": report.last_open_time_ms,
        "candle_count": len(report.candles),
        "gaps": [list(gap) for gap in report.gaps],
        "sha256": digest,
        "data_file": data_path.name,
        "requested_start_time_ms": requested_start_time_ms,
        "requested_end_time_ms": requested_end_time_ms,
        "expected_candle_count": expected_count,
        "missing_candle_count": missing_count,
        "coverage_ppm": coverage_ppm,
        "source_metadata": source_metadata or {},
    }
    manifest_bytes = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode("utf-8")
    # Write data first; publish manifest last as the commit marker.
    _atomic_write(data_path, data)
    try:
        _atomic_write(manifest_path, manifest_bytes)
    except Exception:
        try:
            data_path.unlink()
        except OSError:
            pass
        raise
    return manifest
