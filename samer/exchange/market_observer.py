"""Read-only bridge from fresh order-book snapshots to liquidity diagnostics."""
from __future__ import annotations

from decimal import Decimal

from samer.exchange.order_book_metrics import OrderBookMetrics, compute_order_book_metrics
from samer.exchange.order_book_store import OrderBookStore


class MarketObserver:
    """Expose metrics only for a currently fresh snapshot in the local store."""

    def __init__(
        self,
        store: OrderBookStore,
        *,
        depth_levels: int = 5,
        max_spread_bps: Decimal | str = Decimal("20"),
    ) -> None:
        if not isinstance(store, OrderBookStore):
            raise TypeError("store must be an OrderBookStore")
        if depth_levels <= 0:
            raise ValueError("depth_levels must be positive")
        self._store = store
        self._depth_levels = depth_levels
        self._max_spread_bps = Decimal(str(max_spread_bps))
        if not self._max_spread_bps.is_finite() or self._max_spread_bps < 0:
            raise ValueError("max_spread_bps must be finite and non-negative")

    def observe(
        self,
        symbol: str,
        *,
        now_ms: int,
        target_quantity: Decimal | str | None = None,
    ) -> OrderBookMetrics | None:
        """Return metrics for a fresh book; missing/stale books return None."""
        snapshot = self._store.get(symbol, now_ms)
        if snapshot is None:
            return None
        return compute_order_book_metrics(
            snapshot,
            depth_levels=self._depth_levels,
            target_quantity=target_quantity,
            max_spread_bps=self._max_spread_bps,
        )
