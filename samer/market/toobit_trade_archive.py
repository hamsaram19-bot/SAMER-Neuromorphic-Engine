"""Atomic archive writer for public Toobit USDT-M trade prints."""
from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from pathlib import Path
from typing import Iterable

from samer.neuromorphic.trade_flow import TradePrint


def write_trade_archive(
    trades: Iterable[tuple[str, TradePrint]],
    output_dir: str | Path,
    *,
    capture_started_at: str,
    capture_finished_at: str,
    source: str = "Toobit USDT-M public trade WebSocket",
) -> dict:
    """Write public prints as deterministic JSONL and publish manifest last.

    The output directory must not already contain either final archive file.
    Exchange reference v is retained as opaque text; it is not assumed to be
    a unique sequence or used for deduplication.
    """
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    data_path = destination / "trades.jsonl"
    manifest_path = destination / "manifest.json"
    if data_path.exists() or manifest_path.exists():
        raise FileExistsError("trade archive destination already contains a committed archive")

    rows: list[dict] = []
    per_symbol: Counter[str] = Counter()
    timestamps: list[int] = []
    for symbol, trade in trades:
        if not isinstance(symbol, str) or not symbol:
            raise ValueError("archive trade requires a symbol")
        if type(trade.buyer_is_maker) is not bool:
            raise ValueError("buyer_is_maker must be boolean")
        if trade.timestamp_ms < 0 or not trade.price.is_finite() or trade.price <= 0:
            raise ValueError("trade timestamp and price must be valid")
        if not trade.quantity.is_finite() or trade.quantity <= 0:
            raise ValueError("trade quantity must be valid")
        rows.append({
            "symbol": symbol,
            "timestamp_ms": trade.timestamp_ms,
            "price": str(trade.price),
            "quantity": str(trade.quantity),
            "buyer_is_maker": trade.buyer_is_maker,
            "inferred_taker_side": trade.taker_side,
            "exchange_reference_v_opaque": trade.exchange_reference,
        })
        per_symbol[symbol] += 1
        timestamps.append(trade.timestamp_ms)

    payload = "".join(
        json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n"
        for row in rows
    ).encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()
    data_tmp = destination / "trades.jsonl.tmp"
    manifest_tmp = destination / "manifest.json.tmp"
    data_tmp.write_bytes(payload)
    os.replace(data_tmp, data_path)
    manifest = {
        "schema_version": 1,
        "source": source,
        "capture_started_at": capture_started_at,
        "capture_finished_at": capture_finished_at,
        "trade_count": len(rows),
        "per_symbol_count": dict(sorted(per_symbol.items())),
        "first_trade_timestamp_ms": min(timestamps) if timestamps else None,
        "last_trade_timestamp_ms": max(timestamps) if timestamps else None,
        "trades_jsonl_sha256": digest,
        "buyer_is_maker_semantics": "provisional WS m to REST ibm mapping; one opposite exact-tuple match observed; not exchange-confirmed",
        "trade_side_signal_eligible": False,
        "exchange_reference_semantics": "opaque; not used for deduplication or sequence validation",
    }
    manifest_tmp.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(manifest_tmp, manifest_path)
    return manifest
