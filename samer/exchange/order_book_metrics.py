"""Read-only microstructure metrics derived from one validated depth snapshot."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from samer.exchange.order_book import OrderBookSnapshot


@dataclass(frozen=True)
class SideExecutionEstimate:
    requested_quantity: Decimal
    filled_quantity: Decimal
    vwap: Decimal | None
    slippage_bps: Decimal | None
    complete: bool


@dataclass(frozen=True)
class OrderBookMetrics:
    symbol: str
    timestamp_ms: int
    mid_price: Decimal
    spread: Decimal
    spread_bps: Decimal
    bid_quantity: Decimal
    ask_quantity: Decimal
    quantity_imbalance: Decimal
    buy_estimate: SideExecutionEstimate | None
    sell_estimate: SideExecutionEstimate | None
    diagnostics: tuple[str, ...]


def _execution(levels: tuple[tuple[Decimal, Decimal], ...], requested: Decimal,
               reference: Decimal, *, buy: bool) -> SideExecutionEstimate:
    remaining = requested
    filled = Decimal("0")
    quote_value = Decimal("0")
    for price, available in levels:
        take = min(remaining, available)
        filled += take
        quote_value += take * price
        remaining -= take
        if remaining == 0:
            break
    complete = remaining == 0
    vwap = quote_value / filled if filled > 0 else None
    if complete and vwap is not None:
        raw = (vwap - reference) / reference * Decimal("10000")
        slippage = raw if buy else -raw
    else:
        slippage = None
    return SideExecutionEstimate(requested, filled, vwap, slippage, complete)


def compute_order_book_metrics(
    snapshot: OrderBookSnapshot,
    *,
    depth_levels: int = 5,
    target_quantity: Decimal | str | None = None,
    max_spread_bps: Decimal | str = Decimal("20"),
) -> OrderBookMetrics:
    """Compute snapshot-only metrics; quantities retain the venue's raw unit.

    No contract multiplier, underlying conversion, quote notional, or order action
    is inferred here. target_quantity uses the same raw quantity unit as depth levels.
    """
    if depth_levels <= 0:
        raise ValueError("depth_levels must be positive")
    threshold = Decimal(str(max_spread_bps))
    if not threshold.is_finite() or threshold < 0:
        raise ValueError("max_spread_bps must be finite and non-negative")
    target = None if target_quantity is None else Decimal(str(target_quantity))
    if target is not None and (not target.is_finite() or target <= 0):
        raise ValueError("target_quantity must be finite and positive")

    best_bid = snapshot.bids[0][0]
    best_ask = snapshot.asks[0][0]
    mid = (best_bid + best_ask) / Decimal("2")
    spread = best_ask - best_bid
    spread_bps = spread / mid * Decimal("10000")
    bid_qty = sum((qty for _, qty in snapshot.bids[:depth_levels]), Decimal("0"))
    ask_qty = sum((qty for _, qty in snapshot.asks[:depth_levels]), Decimal("0"))
    total = bid_qty + ask_qty
    imbalance = (bid_qty - ask_qty) / total if total else Decimal("0")

    diagnostics: list[str] = []
    if spread_bps > threshold:
        diagnostics.append("wide_spread")
    if bid_qty == 0 or ask_qty == 0:
        diagnostics.append("one_sided_depth")
    if abs(imbalance) >= Decimal("0.8"):
        diagnostics.append("high_depth_imbalance")

    buy = _execution(snapshot.asks, target, mid, buy=True) if target is not None else None
    sell = _execution(snapshot.bids, target, mid, buy=False) if target is not None else None
    if buy is not None and not buy.complete:
        diagnostics.append("insufficient_ask_depth_for_target")
    if sell is not None and not sell.complete:
        diagnostics.append("insufficient_bid_depth_for_target")

    return OrderBookMetrics(
        symbol=snapshot.symbol, timestamp_ms=snapshot.timestamp_ms,
        mid_price=mid, spread=spread, spread_bps=spread_bps,
        bid_quantity=bid_qty, ask_quantity=ask_qty,
        quantity_imbalance=imbalance, buy_estimate=buy, sell_estimate=sell,
        diagnostics=tuple(diagnostics),
    )
