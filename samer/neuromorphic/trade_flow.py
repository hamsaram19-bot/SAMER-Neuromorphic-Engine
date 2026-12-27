"""Validated Toobit trade-side flow; never infer aggressor identity from m.

The USDT-M public trade stream documents m=true as buy and m=false as sell,
but does not explicitly define m as the taker/aggressor side. This module
therefore measures exchange-reported buy/sell notional imbalance only.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable


@dataclass(frozen=True)
class TradePrint:
    timestamp_ms: int
    price: Decimal
    quantity: Decimal
    buyer_is_maker: bool
    exchange_reference: str | None = None

    @property
    def taker_side(self) -> str:
        """The taker is opposite the maker in a matched maker/taker trade."""
        return "sell" if self.buyer_is_maker else "buy"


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
    """Aggregate exchange-reported buy/sell notional in [start_ms, end_ms]."""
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
        if type(item.buyer_is_maker) is not bool:
            raise ValueError("buyer_is_maker must be a boolean")
        if item.taker_side == "buy":
            buy += notional
        else:
            sell += notional
    total = buy + sell
    if total <= 0:
        raise ValueError("trade-flow notional must be positive")
    return TradeFlowWindow(
        start_ms, end_ms, len(rows), buy, sell, (buy - sell) / total, total,
    )


def build_trade_flow_evidence(
    window: TradeFlowWindow,
    *,
    observed_at_ms: int,
    ttl_ms: int = 5_000,
):
    """Build bounded exchange-reported trade-side evidence, not aggressor flow."""
    from samer.neuromorphic.evidence import SpecialistEvidence

    if ttl_ms <= 0 or observed_at_ms < window.end_ms:
        raise ValueError("invalid evidence timestamp or TTL")
    value = max(Decimal("-1"), min(Decimal("1"), window.signed_imbalance))
    # A single recent REST/WS exact-tuple comparison disagreed. Keep this
    # channel diagnostic-only until Toobit confirms m semantics in writing.
    confidence = Decimal("0")
    return SpecialistEvidence(
        "trade_side_flow", value, confidence, observed_at_ms,
        observed_at_ms + ttl_ms,
        ("m_to_buyer_maker_mapping_provisional", "exchange_semantics_not_authoritatively_confirmed", "diagnostic_only_zero_confidence"),
    )
