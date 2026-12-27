"""Optional Toobit USDT-M public market WebSocket stream."""
from __future__ import annotations
import json
import time
from typing import AsyncIterator

WS_URL = "wss://stream.toobit.com/quote/ws/v1"

async def stream_market(symbols: list[str], topic: str = "realtimes") -> AsyncIterator[dict]:
    if not symbols or topic not in {"realtimes", "trade", "depth", "markPrice"}:
        raise ValueError("A symbol list and supported market topic are required")
    try:
        from websockets.asyncio.client import connect
    except ImportError as exc:
        raise RuntimeError("Install the optional websocket dependency: pip install '.[ws]'") from exc
    async with connect(WS_URL, ping_interval=None, close_timeout=5, max_size=2**20) as ws:
        await ws.send(json.dumps({"symbol": ",".join(symbols), "topic": topic,
                                  "event": "sub", "params": {"binary": "false"}}))
        last_ping = time.monotonic()
        while True:
            if time.monotonic() - last_ping >= 30:
                await ws.send(json.dumps({"ping": int(time.time() * 1000)}))
                last_ping = time.monotonic()
            try:
                raw = await __import__("asyncio").wait_for(ws.recv(), timeout=35)
            except TimeoutError:
                raise ConnectionError("Toobit WebSocket heartbeat/data timeout")
            if isinstance(raw, bytes):
                raise ValueError("Unexpected binary WebSocket frame; refusing undecoded market data")
            message = json.loads(raw)
            if "data" in message:
                yield message
