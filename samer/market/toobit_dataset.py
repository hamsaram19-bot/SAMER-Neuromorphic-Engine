"""Strict loader for hash-verified Toobit USDT-M candle archives."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from samer.config import ALLOWED_ASSETS
from samer.market.historical_data import HistoricalCandle, validate_klines


def load_toobit_15m_dataset(
    directory: str | Path, asset: str, *, require_complete: bool = True,
) -> tuple[HistoricalCandle, ...]:
    """Load exact Toobit source data; partial range use must be explicitly opted in."""
    if asset not in ALLOWED_ASSETS:
        raise ValueError("asset is not allowlisted")
    root = Path(directory) / f"{asset.lower()}_15m_6mo"
    data_path = root.with_suffix(".jsonl")
    manifest_path = root.with_suffix(".manifest.json")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        raw = data_path.read_bytes()
    except (OSError, json.JSONDecodeError):
        raise ValueError("Toobit dataset or manifest is unavailable or invalid") from None
    if manifest.get("source") != "toobit_public_usdtm_klines":
        raise ValueError("dataset source is not Toobit public USDT-M klines")
    if manifest.get("asset") != asset or manifest.get("interval") != "15m":
        raise ValueError("Toobit dataset asset or interval mismatch")
    if manifest.get("sha256") != hashlib.sha256(raw).hexdigest():
        raise ValueError("Toobit dataset SHA-256 mismatch")
    if manifest.get("gaps") != []:
        raise ValueError("Toobit dataset contains gaps")
    if require_complete and (
        manifest.get("missing_candle_count") != 0
        or manifest.get("coverage_ppm") != 1_000_000
    ):
        raise ValueError("Toobit dataset is partial; explicit partial-range opt-in required")
    symbol = manifest.get("symbol")
    if not isinstance(symbol, str) or not symbol.endswith("-SWAP-USDT"):
        raise ValueError("manifest does not contain an exact linear USDT-M contract symbol")

    rows = []
    try:
        for line in raw.decode("utf-8").splitlines():
            item = json.loads(line)
            if not isinstance(item, dict):
                raise ValueError("dataset row must be an object")
            if item.get("asset") != asset or item.get("symbol") != symbol or item.get("interval") != "15m":
                raise ValueError("Toobit candle row metadata mismatch")
            rows.append([
                item["open_time_ms"], item["open"], item["high"], item["low"],
                item["close"], item["volume"], None, item.get("quote_volume"), item.get("trades"),
            ])
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ValueError("Toobit candle archive contains malformed rows") from exc
    report = validate_klines(rows, asset=asset, symbol=symbol, interval="15m")
    if report.gaps:
        raise ValueError("Toobit dataset contains internal 15m gaps")
    if len(report.candles) != manifest.get("candle_count"):
        raise ValueError("Toobit dataset candle count does not match manifest")
    if report.first_open_time_ms != manifest.get("first_open_time_ms") or report.last_open_time_ms != manifest.get("last_open_time_ms"):
        raise ValueError("Toobit dataset time bounds do not match manifest")
    return report.candles
