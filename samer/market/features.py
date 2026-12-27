"""Small deterministic features derived from validated market observations."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from samer.exchange.order_book_metrics import OrderBookMetrics


@dataclass(frozen=True)
class MarketFeatures:
    symbol: str
    observed_at_ms: int
    mid_price: Decimal
    spread_bps: Decimal
    depth_imbalance: Decimal
    visible_bid_quantity: Decimal
    visible_ask_quantity: Decimal
    return_bps: Decimal | None
    mean_abs_return_bps: Decimal | None
    valid: bool
    reason_codes: tuple[str, ...]


def extract_market_features(
    metrics: OrderBookMetrics,
    *,
    previous_mid: Decimal | str | None = None,
    prior_returns_bps: tuple[Decimal, ...] = (),
    max_history: int = 32,
) -> MarketFeatures:
    """Extract bounded features; caller supplies only prior (never future) returns."""
    if max_history <= 0:
        raise ValueError("max_history must be positive")
    prior = tuple(Decimal(str(value)) for value in prior_returns_bps[-max_history:])
    if any(not value.is_finite() for value in prior):
        raise ValueError("prior returns must be finite")
    previous = None if previous_mid is None else Decimal(str(previous_mid))
    if previous is not None and (not previous.is_finite() or previous <= 0):
        raise ValueError("previous_mid must be finite and positive")

    reasons = list(metrics.diagnostics)
    ret = None
    if previous is not None:
        ret = (metrics.mid_price - previous) / previous * Decimal("10000")
    returns = prior + ((ret,) if ret is not None else ())
    returns = returns[-max_history:]
    volatility = (
        sum((abs(value) for value in returns), Decimal("0")) / Decimal(len(returns))
        if returns else None
    )
    valid = metrics.mid_price > 0 and metrics.spread_bps >= 0
    if not valid:
        reasons.append("invalid_price_or_spread")
    if ret is None:
        reasons.append("insufficient_history_for_return")
    if volatility is None:
        reasons.append("insufficient_history_for_volatility")

    return MarketFeatures(
        symbol=metrics.symbol,
        observed_at_ms=metrics.timestamp_ms,
        mid_price=metrics.mid_price,
        spread_bps=metrics.spread_bps,
        depth_imbalance=metrics.quantity_imbalance,
        visible_bid_quantity=metrics.bid_quantity,
        visible_ask_quantity=metrics.ask_quantity,
        return_bps=ret,
        mean_abs_return_bps=volatility,
        valid=valid,
        reason_codes=tuple(dict.fromkeys(reasons)),
    )
