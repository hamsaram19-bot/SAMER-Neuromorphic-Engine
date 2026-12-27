"""Strict loader for the separately archived Binance Vision research dataset."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from samer.config import ALLOWED_ASSETS
from samer.market.historical_data import HistoricalCandle, validate_klines


def load_binance_15m_dataset(directory: str | Path, asset: str) -> tuple[HistoricalCandle, ...]:
    """Load one asset only after manifest, source, hash, coverage and gaps validate."""
    if asset not in ALLOWED_ASSETS:
        raise ValueError("asset is not allowlisted")
    root = Path(directory)
    stem = asset.lower() + "_15m_6mo"
    data_path = root / (stem + ".jsonl")
    manifest_path = root / (stem + ".manifest.json")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("dataset manifest is unavailable or invalid") from exc
    if manifest.get("source") != "binance_vision_usdm_daily_klines":
        raise ValueError("dataset source is not the accepted Binance Vision archive")
    if manifest.get("asset") != asset or manifest.get("interval") != "15m":
        raise ValueError("dataset asset or interval does not match request")
    if manifest.get("missing_candle_count") != 0 or manifest.get("coverage_ppm") != 1_000_000:
        raise ValueError("dataset manifest does not declare complete coverage")
    if manifest.get("gaps") != []:
        raise ValueError("dataset manifest contains candle gaps")
    try:
        raw = data_path.read_bytes()
    except OSError as exc:
        raise ValueError("dataset JSONL file is unavailable") from exc
    digest = hashlib.sha256(raw).hexdigest()
    if digest != manifest.get("sha256"):
        raise ValueError("dataset JSONL SHA-256 does not match manifest")

    rows: list[list[object]] = []
    try:
        for line in raw.decode("utf-8").splitlines():
            item = json.loads(line)
            if not isinstance(item, dict):
                raise ValueError("dataset row must be an object")
            if item.get("asset") != asset or item.get("symbol") != manifest.get("source_metadata", {}).get("symbol"):
                raise ValueError("dataset row instrument metadata mismatch")
            if item.get("interval") != "15m":
                raise ValueError("dataset row interval mismatch")
            rows.append([
                item["open_time_ms"], item["open"], item["high"], item["low"],
                item["close"], item["volume"], None, item.get("quote_volume"),
                item.get("trades"),
            ])
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ValueError("dataset JSONL contains malformed rows") from exc

    report = validate_klines(
        rows, asset=asset,
        symbol=str(manifest["source_metadata"]["symbol"]), interval="15m",
    )
    if report.gaps:
        raise ValueError("dataset contains internal 15m candle gaps")
    if len(report.candles) != manifest.get("candle_count") or len(report.candles) != manifest.get("expected_candle_count"):
        raise ValueError("dataset candle count does not match manifest")
    if report.first_open_time_ms != manifest.get("first_open_time_ms") or report.last_open_time_ms != manifest.get("last_open_time_ms"):
        raise ValueError("dataset time range does not match manifest")
    return report.candles
