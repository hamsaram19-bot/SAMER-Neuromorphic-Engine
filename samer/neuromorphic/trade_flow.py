"""Trade-flow aggregation for explicitly decoded exchange trade prints.

This module does not guess Toobit's topic schema. The exchange adapter must
supply validated prints with an authoritative aggressor side. OHLCV volume
must never be converted into buyer/seller flow.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable

from samer.neuromorphic.evidence import SpecialistEvidence


@dataclass(frozen=True)
class TradePrint:
    timestamp_ms: int
    price: Decimal
    quantity: Decimal
    aggressor_side: str


@dataclass(frozen=True)
class TradeFlowWindow:
    start_ms: int
    end_ms: int
    trade_count: int
    buy_notional: Decimal
    sell_notional: Decimal
    signed_imbalance: Decimal
    total_notional: Decimal


def aggregate_trade_flow(
    trades: Iterable[TradePrint],
    *,
    start_ms: int,
    end_ms: int,
    minimum_trades: int = 5,
) -> TradeFlowWindow:
    """Aggregate real prints in [start_ms, end_ms], fail-closed on bad data."""
    if start_ms < 0 or end_ms <= start_ms or minimum_trades <= 0:
        raise ValueError("invalid trade-flow window")
    rows = tuple(trades)
    if len(rows) < minimum_trades:
        raise ValueError("insufficient trade prints")
    previous = -1
    buy = Decimal("0")
    sell = Decimal("0")
    for item in rows:
        if item.timestamp_ms < start_ms or item.timestamp_ms > end_ms:
            raise ValueError("trade timestamp outside requested window")
        if item.timestamp_ms < previous:
            raise ValueError("trade prints must be chronological")
        previous = item.timestamp_ms
        if (not item.price.is_finite() or item.price <= 0
                or not item.quantity.is_finite() or item.quantity <= 0):
            raise ValueError("trade price and quantity must be finite and positive")
        notional = item.price * item.quantity
        side = item.aggressor_side.lower()
        if side == "buy":
            buy += notional
        elif side == "sell":
            sell += notional
        else:
            raise ValueError("aggressor_side must be authoritative buy or sell")
    total = buy + sell
    if total <= 0:
        raise ValueError("trade-flow notional must be positive")
    imbalance = (buy - sell) / total
    return TradeFlowWindow(start_ms, end_ms, len(rows), buy, sell, imbalance, total)


def build_trade_flow_evidence(
    window: TradeFlowWindow,
    *,
    observed_at_ms: int,
    ttl_ms: int = 5_000,
) -> SpecialistEvidence:
    """Convert a validated real-trade window to bounded directional evidence."""
    if ttl_ms <= 0 or observed_at_ms < window.end_ms:
        raise ValueError("invalid evidence timestamp or TTL")
    value = max(Decimal("-1"), min(Decimal("1"), window.signed_imbalance))
    confidence = min(Decimal("1"), abs(value))
    return SpecialistEvidence(
        "trade_flow", value, confidence, observed_at_ms,
        observed_at_ms + ttl_ms,
        ("real_trade_aggressor_imbalance",),
    )
