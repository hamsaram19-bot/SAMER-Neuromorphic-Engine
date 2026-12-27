"""Bounded public-only Toobit USDT-M trade WebSocket/REST side probe.

No credentials, account streams, order methods, or order submission are used.
Only aggregate diagnostics are written; raw trade prints are never persisted.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from samer.exchange.toobit import ToobitReadOnlyClient
from samer.exchange.toobit_ws import WS_URL, parse_toobit_trade_message


async def probe(duration_seconds: int) -> dict:
    from websockets.asyncio.client import connect

    client = ToobitReadOnlyClient(timeout=8)
    contracts = client.eligible_contracts()
    symbols = {
        asset: contracts[asset]["symbol"]
        for asset in ("BTC", "ETH", "SOL", "TRX", "XAU")
        if asset in contracts and contracts[asset].get("symbol")
    }
    result = {
        "source": "Toobit USDT-M public trade WebSocket and recent-trades REST",
        "endpoint": WS_URL,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "duration_limit_seconds": duration_seconds,
        "eligible_symbols": symbols,
        "status": "no_data",
        "frames": 0,
        "trades": 0,
        "per_symbol": {},
        "side_semantics_crosscheck": {},
        "errors": [],
        "raw_trade_payloads_saved": False,
        "credentials_used": False,
        "orders_submitted": False,
    }
    if not symbols:
        result["status"] = "no_eligible_contracts"
        return result

    # REST documents ibm as isBuyerMaker. Preserve it as a separate reference
    # and correlate exact (timestamp, price, quantity) tuples with WS trades.
    rest_reference: dict[str, dict[tuple[int, Decimal, Decimal], list[bool]]] = {}
    counts = {asset: Counter() for asset in symbols}
    for asset in symbols:
        try:
            rows = client.recent_trades(asset, limit=60)
            reference: dict[tuple[int, Decimal, Decimal], list[bool]] = defaultdict(list)
            for row in rows:
                try:
                    key = (
                        int(row["t"]), Decimal(str(row["p"])), Decimal(str(row["q"])),
                    )
                    if (key[0] >= 0 and key[1].is_finite() and key[1] > 0
                            and key[2].is_finite() and key[2] > 0):
                        reference[key].append(row["ibm"])
                except (ValueError, TypeError, ArithmeticError):
                    counts[asset]["rest_invalid_rows"] += 1
            rest_reference[asset] = reference
            counts[asset]["rest_reference_rows"] = len(rows)
        except Exception as exc:
            rest_reference[asset] = {}
            counts[asset]["rest_reference_error"] += 1
            result["errors"].append(f"rest_{asset}:{type(exc).__name__}")

    timestamps: list[int] = []
    deadline = time.monotonic() + duration_seconds
    try:
        async with connect(
            WS_URL, ping_interval=None, close_timeout=3, max_size=2**20,
            open_timeout=8,
        ) as ws:
            await ws.send(json.dumps({
                "symbol": ",".join(symbols.values()),
                "topic": "trade",
                "event": "sub",
                "params": {"binary": "false"},
            }))
            while time.monotonic() < deadline:
                remaining = deadline - time.monotonic()
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
                except TimeoutError:
                    break
                if isinstance(raw, bytes):
                    result["errors"].append("unexpected_binary_frame")
                    continue
                try:
                    message = json.loads(raw)
                except json.JSONDecodeError:
                    result["errors"].append("invalid_json_frame")
                    continue
                if isinstance(message, dict) and "ping" in message:
                    await ws.send(json.dumps({"pong": message["ping"]}))
                    continue
                if not isinstance(message, dict) or message.get("topic") != "trade":
                    continue
                asset = next(
                    (name for name, symbol in symbols.items()
                     if message.get("symbol") == symbol),
                    None,
                )
                if asset is None:
                    result["errors"].append("unsubscribed_symbol_frame")
                    continue
                try:
                    parsed = parse_toobit_trade_message(
                        message, expected_symbols={symbols[asset]},
                    )
                except (TypeError, ValueError) as exc:
                    result["errors"].append(f"schema_rejected:{type(exc).__name__}")
                    continue
                result["frames"] += 1
                for trade in parsed:
                    counts[asset][f"taker_{trade.taker_side}"] += 1
                    counts[asset]["buyer_is_maker_true" if trade.buyer_is_maker else "buyer_is_maker_false"] += 1
                    counts[asset]["parsed"] += 1
                    timestamps.append(trade.timestamp_ms)
                    result["trades"] += 1

                    key = (trade.timestamp_ms, trade.price, trade.quantity)
                    candidates = rest_reference[asset].get(key, [])
                    if candidates:
                        ibm = candidates.pop()
                        ws_m_true = trade.buyer_is_maker
                        counts[asset]["rest_ws_exact_matches"] += 1
                        if ws_m_true == ibm:
                            counts[asset]["ws_m_matches_rest_ibm"] += 1
                        else:
                            counts[asset]["ws_m_opposes_rest_ibm"] += 1
                    else:
                        counts[asset]["rest_ws_unmatched"] += 1
        result["status"] = "received_valid_trade_frames" if result["trades"] else "connected_no_trades"
    except Exception as exc:
        result["status"] = "connection_or_exchange_error"
        result["errors"].append(type(exc).__name__)

    result["per_symbol"] = {
        asset: dict(counter) for asset, counter in counts.items()
    }
    matched_same = sum(c["ws_m_matches_rest_ibm"] for c in counts.values())
    matched_opposite = sum(c["ws_m_opposes_rest_ibm"] for c in counts.values())
    result["side_semantics_crosscheck"] = {
        "rest_reference_field": "ibm (documented isBuyerMaker)",
        "websocket_field": "m (documented true=buy, false=sell)",
        "exact_matches": matched_same + matched_opposite,
        "ws_m_true_equals_rest_ibm_true": matched_same,
        "ws_m_true_equals_rest_ibm_false": matched_opposite,
        "interpretation": (
            "ws_m_tracks_buyer_maker_flag_in_observed_matches"
            if matched_same > 0 and matched_opposite == 0 else
            "ws_m_tracks_buyer_taker_direction_in_observed_matches"
            if matched_opposite > 0 and matched_same == 0 else
            "inconclusive_or_mixed_mapping"
        ),
        "authoritative_semantics_still_require_exchange_confirmation": True,
    }
    if timestamps:
        result["first_trade_timestamp_ms"] = min(timestamps)
        result["last_trade_timestamp_ms"] = max(timestamps)
    result["finished_at"] = datetime.now(timezone.utc).isoformat()
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--duration-seconds", type=int, default=25)
    parser.add_argument("--output", type=Path, default=Path("toobit-trade-probe.json"))
    args = parser.parse_args()
    if not 5 <= args.duration_seconds <= 60:
        parser.error("duration must be between 5 and 60 seconds")
    try:
        result = asyncio.run(probe(args.duration_seconds))
    except Exception as exc:
        result = {
            "status": "probe_setup_error",
            "errors": [type(exc).__name__],
            "credentials_used": False,
            "orders_submitted": False,
        }
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
