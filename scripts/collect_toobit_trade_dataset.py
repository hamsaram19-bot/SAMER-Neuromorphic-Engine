"""Collect a bounded public Toobit USDT-M trade dataset (read-only)."""
from __future__ import annotations

import argparse
import asyncio
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from samer.exchange.toobit import ToobitReadOnlyClient
from samer.exchange.toobit_ws import WS_URL, parse_toobit_trade_message
from samer.market.toobit_trade_archive import write_trade_archive
from samer.neuromorphic.trade_flow import TradePrint


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def collect(duration_seconds: int, output_dir: Path) -> dict:
    from websockets.asyncio.client import connect

    started_at = utc_now()
    client = ToobitReadOnlyClient(timeout=8)
    contracts = client.eligible_contracts()
    symbols = {
        asset: contracts[asset]["symbol"]
        for asset in ("BTC", "ETH", "SOL", "TRX", "XAU")
        if asset in contracts and contracts[asset].get("symbol")
    }
    if not symbols:
        raise RuntimeError("no eligible allowlisted Toobit USDT-M contracts found")

    captured: list[tuple[str, TradePrint]] = []
    per_symbol: dict[str, int] = {asset: 0 for asset in symbols}
    frames = 0
    errors: list[str] = []
    status = "completed"
    deadline = time.monotonic() + duration_seconds
    next_ping = time.monotonic() + 30

    try:
        async with connect(
            WS_URL, ping_interval=None, close_timeout=5, max_size=2**20,
            open_timeout=8,
        ) as ws:
            await ws.send(json.dumps({
                "symbol": ",".join(symbols.values()),
                "topic": "trade",
                "event": "sub",
                "params": {"binary": "false"},
            }))
            while time.monotonic() < deadline:
                now = time.monotonic()
                remaining = deadline - now
                wait_for = min(remaining, max(0.1, next_ping - now))
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=wait_for)
                except TimeoutError:
                    if time.monotonic() >= deadline:
                        break
                    ping_ms = int(time.time() * 1000)
                    await ws.send(json.dumps({"ping": ping_ms}))
                    next_ping = time.monotonic() + 30
                    continue
                if isinstance(raw, bytes):
                    errors.append("unexpected_binary_frame")
                    continue
                try:
                    message = json.loads(raw)
                except json.JSONDecodeError:
                    errors.append("invalid_json_frame")
                    continue
                if isinstance(message, dict) and "ping" in message:
                    await ws.send(json.dumps({"pong": message["ping"]}))
                    continue
                if isinstance(message, dict) and "pong" in message:
                    continue
                if not isinstance(message, dict) or message.get("topic") != "trade":
                    continue
                asset = next(
                    (name for name, symbol in symbols.items()
                     if message.get("symbol") == symbol),
                    None,
                )
                if asset is None:
                    errors.append("unsubscribed_symbol_frame")
                    continue
                try:
                    parsed = parse_toobit_trade_message(
                        message, expected_symbols={symbols[asset]},
                    )
                except (TypeError, ValueError) as exc:
                    errors.append(f"schema_rejected:{type(exc).__name__}")
                    continue
                frames += 1
                cap_reached = False
                for trade in parsed:
                    captured.append((symbols[asset], trade))
                    per_symbol[asset] += 1
                    if len(captured) >= 200_000:
                        status = "stopped_at_safety_trade_cap"
                        cap_reached = True
                        break
                if cap_reached:
                    break
    except Exception as exc:
        status = "partial_after_transport_error" if captured else "transport_error"
        errors.append(type(exc).__name__)

    finished_at = utc_now()
    manifest = write_trade_archive(
        captured,
        output_dir,
        capture_started_at=started_at,
        capture_finished_at=finished_at,
    )
    summary = {
        "status": status,
        "endpoint": WS_URL,
        "duration_limit_seconds": duration_seconds,
        "eligible_symbols": symbols,
        "frames": frames,
        "trade_count": len(captured),
        "per_symbol_count": per_symbol,
        "errors": errors,
        "credentials_used": False,
        "orders_submitted": False,
        "raw_exchange_frames_saved": False,
        "archive_manifest": manifest,
    }
    (output_dir / "capture-summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--duration-seconds", type=int, default=300)
    parser.add_argument("--output-dir", type=Path, default=None)
    args = parser.parse_args()
    if not 30 <= args.duration_seconds <= 300:
        parser.error("duration must be between 30 and 300 seconds")
    output_dir = args.output_dir or Path(
        "toobit-trade-dataset-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    )
    try:
        result = asyncio.run(collect(args.duration_seconds, output_dir))
    except Exception as exc:
        result = {
            "status": "collector_setup_error",
            "errors": [type(exc).__name__],
            "credentials_used": False,
            "orders_submitted": False,
        }
        print(json.dumps(result, indent=2, sort_keys=True))
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["status"] in {"completed", "stopped_at_safety_trade_cap"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
