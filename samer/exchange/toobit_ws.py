"""Optional Toobit USDT-M public market WebSocket stream."""
from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from typing import AsyncIterator

from samer.exchange.market_health import FeedHealth, MarketDataHealth
from samer.exchange.order_book import parse_depth_snapshot

WS_URL = "wss://stream.toobit.com/quote/ws/v1"
TimestampExtractor = Callable[[dict], int | None]
SequenceExtractor = Callable[[dict], int | None]


class MarketFeedUnhealthy(RuntimeError):
    """Raised when a market message cannot be trusted for decision-making."""

    def __init__(self, health: FeedHealth):
        self.health = health
        super().__init__(f"Unhealthy market feed: {health.reason}")


def validate_market_message(
    message: dict,
    timestamp_extractor: TimestampExtractor,
    sequence_extractor: SequenceExtractor | None = None,
    health: MarketDataHealth | None = None,
    now_ms: int | None = None,
) -> FeedHealth:
    """Validate freshness using caller-supplied, exchange-documented field mappings.

    Toobit message schemas vary by topic. Requiring explicit extractors avoids
    silently guessing timestamp or sequence field names.
    """
    checker = health or MarketDataHealth()
    try:
        timestamp = timestamp_extractor(message)
        sequence = sequence_extractor(message) if sequence_extractor else None
        if timestamp is not None:
            timestamp = int(timestamp)
        if sequence is not None:
            sequence = int(sequence)
    except (KeyError, TypeError, ValueError, OverflowError):
        return FeedHealth(False, False, None, "invalid_market_metadata")
    return checker.observe(timestamp, sequence=sequence, now_ms=now_ms)


async def stream_market(
    symbols: list[str], topic: str = "realtimes"
) -> AsyncIterator[dict]:
    if not symbols or topic not in {"realtimes", "trade", "depth", "markPrice"}:
        raise ValueError("A symbol list and supported market topic are required")
    try:
        from websockets.asyncio.client import connect
    except ImportError as exc:
        raise RuntimeError("Install the optional websocket dependency: pip install '.[ws]'") from exc
    async with connect(WS_URL, ping_interval=None, close_timeout=5, max_size=2**20) as ws:
        await ws.send(json.dumps({
            "symbol": ",".join(symbols),
            "topic": topic,
            "event": "sub",
            "params": {"binary": "false"},
        }))
        while True:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=25)
            except TimeoutError:
                await ws.send(json.dumps({"ping": int(time.time() * 1000)}))
                continue
            if isinstance(raw, bytes):
                raise ValueError("Unexpected binary WebSocket frame; refusing undecoded market data")
            message = json.loads(raw)
            if "data" in message:
                yield message


async def stream_market_checked(
    symbols: list[str],
    timestamp_extractor: TimestampExtractor,
    topic: str = "realtimes",
    sequence_extractor: SequenceExtractor | None = None,
    health: MarketDataHealth | None = None,
) -> AsyncIterator[dict]:
    """Yield only fresh, sequence-valid messages; fail closed on unhealthy data.

    The caller must supply extractors matching the documented schema for the
    selected topic. A sequence gap raises and requires caller-side resync.
    """
    checker = health or MarketDataHealth()
    awaiting_initial_depth_snapshot = topic == "depth"
    async for message in stream_market(symbols, topic):
        if topic == "depth":
            if awaiting_initial_depth_snapshot and message.get("f") is not True:
                raise MarketFeedUnhealthy(FeedHealth(False, True, None, "missing_initial_depth_snapshot"))
            awaiting_initial_depth_snapshot = False
            parse_depth_snapshot(message)
        result = validate_market_message(
            message,
            timestamp_extractor=timestamp_extractor,
            sequence_extractor=sequence_extractor,
            health=checker,
        )
        if not result.fresh or not result.sequence_ok:
            raise MarketFeedUnhealthy(result)
        yield message


async def stream_market_reconnecting(
    symbols: list[str],
    timestamp_extractor: TimestampExtractor,
    topic: str = "realtimes",
    sequence_extractor: SequenceExtractor | None = None,
    health: MarketDataHealth | None = None,
    reconnect_policy=None,
) -> AsyncIterator[dict]:
    """Reconnect timestamped feeds; depth uses full WS snapshots, never diffs.

    On each new connection the first depth frame must carry f=true and
    replaces the prior partial book. The v field is not a unique sequence.
    Incremental diffDepth is unsupported because no shared REST/WS sequence
    is documented for gap-free snapshot bridging.
    """
    from samer.exchange.reconnect import ReconnectPolicy, reconnecting_stream

    if topic not in {"realtimes", "trade", "markPrice", "depth"}:
        raise ValueError("Unsupported reconnecting market topic")
    if topic == "depth" and sequence_extractor is not None:
        raise ValueError("Toobit depth v is not guaranteed unique; sequence checks are unsupported")

    checker = health or MarketDataHealth()
    policy = reconnect_policy or ReconnectPolicy()

    async def factory():
        checker.reset()
        return stream_market_checked(
            symbols=symbols,
            timestamp_extractor=timestamp_extractor,
            topic=topic,
            sequence_extractor=sequence_extractor,
            health=checker,
        )

    async for message in reconnecting_stream(factory, policy):
        yield message
