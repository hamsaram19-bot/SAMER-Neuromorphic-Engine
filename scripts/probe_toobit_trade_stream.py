"""Bounded public-only Toobit USDT-M trade WebSocket schema probe.

No credentials, account streams, order methods, or order submission are used.
The artifact contains aggregate schema diagnostics only, not raw trade prints.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from samer.exchange.toobit import ToobitReadOnlyClient
from samer.exchange.toobit_ws import WS_URL, parse_toobit_trade_message


async def probe(duration_seconds: int) -> dict:
    from websockets.asyncio.client import connect

    contracts = ToobitReadOnlyClient(timeout=8).eligible_contracts()
    symbols = {
        asset: contracts[asset]["symbol"]
        for asset in ("BTC", "ETH", "SOL", "TRX", "XAU")
        if asset in contracts and contracts[asset].get("symbol")
    }
    result = {
        "source": "Toobit USDT-M public trade WebSocket",
        "endpoint": WS_URL,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "duration_limit_seconds": duration_seconds,
        "eligible_symbols": symbols,
        "status": "no_data",
        "frames": 0,
        "trades": 0,
        "per_symbol": {},
        "errors": [],
        "raw_trade_payloads_saved": False,
        "credentials_used": False,
        "orders_submitted": False,
    }
    if not symbols:
        result["status"] = "no_eligible_contracts"
        return result

    counts = {asset: Counter() for asset in symbols}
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
                    counts[asset][trade.trade_side] += 1
                    counts[asset]["parsed"] += 1
                    timestamps.append(trade.timestamp_ms)
                    result["trades"] += 1
        result["status"] = "received_valid_trade_frames" if result["trades"] else "connected_no_trades"
    except Exception as exc:
        result["status"] = "connection_or_exchange_error"
        result["errors"].append(type(exc).__name__)

    result["per_symbol"] = {
        asset: dict(counter) for asset, counter in counts.items()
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
