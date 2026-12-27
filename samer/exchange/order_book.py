"""Validated immutable snapshots for Toobit USDT-M partial depth."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


@dataclass(frozen=True)
class OrderBookSnapshot:
    symbol: str
    timestamp_ms: int
    version: str | None
    bids: tuple[tuple[Decimal, Decimal], ...]
    asks: tuple[tuple[Decimal, Decimal], ...]


def parse_depth_snapshot(message: dict) -> OrderBookSnapshot:
    """Parse one complete Toobit depth frame; never apply diffDepth deltas."""
    try:
        if message.get("topic") != "depth" or message.get("f") is not True:
            raise ValueError("A first/full depth snapshot frame is required")
        rows = message["data"]
        if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
            raise ValueError("Expected exactly one depth snapshot payload")
        payload = rows[0]
        symbol = payload["s"]
        timestamp_ms = int(payload["t"])
        version = str(payload["v"]) if payload.get("v") is not None else None
        bids = _levels(payload["b"])
        asks = _levels(payload["a"])
    except (KeyError, TypeError, ValueError, OverflowError, InvalidOperation) as exc:
        raise ValueError("Invalid Toobit depth snapshot") from exc
    if not isinstance(symbol, str) or not symbol or timestamp_ms <= 0:
        raise ValueError("Invalid Toobit depth snapshot metadata")
    if not bids or not asks:
        raise ValueError("Both sides of the depth snapshot must be non-empty")
    if any(bids[i][0] <= bids[i + 1][0] for i in range(len(bids) - 1)):
        raise ValueError("Bid levels must be strictly descending")
    if any(asks[i][0] >= asks[i + 1][0] for i in range(len(asks) - 1)):
        raise ValueError("Ask levels must be strictly ascending")
    if bids[0][0] >= asks[0][0]:
        raise ValueError("Crossed or locked order book snapshot")
    return OrderBookSnapshot(symbol, timestamp_ms, version, bids, asks)


def _levels(raw: object) -> tuple[tuple[Decimal, Decimal], ...]:
    if not isinstance(raw, list):
        raise ValueError("Order book levels must be a list")
    result: list[tuple[Decimal, Decimal]] = []
    seen: set[Decimal] = set()
    for level in raw:
        if not isinstance(level, (list, tuple)) or len(level) != 2:
            raise ValueError("Each order book level must contain price and quantity")
        price, quantity = Decimal(str(level[0])), Decimal(str(level[1]))
        if not price.is_finite() or not quantity.is_finite() or price <= 0 or quantity <= 0:
            raise ValueError("Snapshot prices and quantities must be finite and positive")
        if price in seen:
            raise ValueError("Duplicate price level in snapshot")
        seen.add(price)
        result.append((price, quantity))
    return tuple(result)
