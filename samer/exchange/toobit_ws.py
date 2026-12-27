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


async def stream_order_book_reconnecting(
    symbols: list[str],
    timestamp_extractor: TimestampExtractor,
    store,
    reconnect_policy=None,
) -> AsyncIterator:
    """Yield validated partial-book snapshots and invalidate on every disconnect.

    This is a partial-depth view only. It never merges REST snapshots with
    diffDepth deltas and never treats the Toobit v field as a sequence.
    """
    from samer.exchange.order_book_store import OrderBookStore
    from samer.exchange.reconnect import ReconnectPolicy, reconnecting_stream

    if not symbols or not isinstance(store, OrderBookStore):
        raise ValueError("symbols and an OrderBookStore are required")
    policy = reconnect_policy or ReconnectPolicy()

    async def factory():
        store.clear(symbols)

        async def consume():
            try:
                async for message in stream_market_checked(
                    symbols=symbols,
                    timestamp_extractor=timestamp_extractor,
                    topic="depth",
                ):
                    snapshot = parse_depth_snapshot(message)
                    if snapshot.symbol not in symbols:
                        raise ValueError("Depth snapshot symbol was not subscribed")
                    store.replace(snapshot)
                    yield snapshot
            finally:
                # Runs immediately when the transport fails or is cancelled.
                store.clear(symbols)

        return consume()

    stream = reconnecting_stream(factory, policy)
    try:
        async for snapshot in stream:
            yield snapshot
    finally:
        await stream.aclose()


def parse_toobit_trade_message(message: dict, *, expected_symbols: set[str] | None = None):
    """Parse documented USDT-M public trade frames into validated trade prints.

    The WS docs label m=true as buy and false as sell. Read-only REST
    cross-checks against recent-trades ibm (isBuyerMaker) usually match m to
    ibm, but the latest sample included one opposite exact-tuple match. This
    mapping is provisional, not exchange-confirmed. Preserve the observed
    boolean as a provisional buyer_is_maker field; derived taker side must not
    be used as a decision signal. The docs also conflict on v, so it remains
    an opaque reference only.
    """
    from decimal import Decimal, InvalidOperation
    from samer.neuromorphic.trade_flow import TradePrint

    if not isinstance(message, dict) or message.get("topic") != "trade":
        raise ValueError("expected a Toobit trade topic envelope")
    symbol = message.get("symbol")
    if not isinstance(symbol, str) or not symbol:
        raise ValueError("trade envelope requires a symbol")
    if expected_symbols is not None and symbol not in expected_symbols:
        raise ValueError("trade symbol was not subscribed")
    rows = message.get("data")
    if not isinstance(rows, list):
        raise ValueError("trade data must be an array")

    parsed = []
    previous_timestamp = -1
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("trade rows must be objects")
        trade_id = row.get("v")
        timestamp = row.get("t")
        raw_price = row.get("p")
        raw_quantity = row.get("q")
        maker_flag = row.get("m")
        if not isinstance(trade_id, str) or not trade_id:
            raise ValueError("trade reference v must be a non-empty string")
        if isinstance(timestamp, bool) or not isinstance(timestamp, (int, str)):
            raise ValueError("trade timestamp t must be integer milliseconds")
        try:
            timestamp_ms = int(timestamp)
            price = Decimal(str(raw_price))
            quantity = Decimal(str(raw_quantity))
        except (ValueError, TypeError, InvalidOperation, OverflowError):
            raise ValueError("invalid trade timestamp, price, or quantity") from None
        if timestamp_ms < 0 or timestamp_ms < previous_timestamp:
            raise ValueError("trade timestamps must be non-negative and chronological")
        if type(maker_flag) is not bool:
            raise ValueError("trade side flag m must be a boolean")
        if not price.is_finite() or price <= 0 or not quantity.is_finite() or quantity <= 0:
            raise ValueError("trade price and quantity must be finite and positive")
        parsed.append(TradePrint(
            timestamp_ms=timestamp_ms,
            price=price,
            quantity=quantity,
            buyer_is_maker=maker_flag,
            exchange_reference=trade_id,
        ))
        previous_timestamp = timestamp_ms
    return tuple(parsed)
