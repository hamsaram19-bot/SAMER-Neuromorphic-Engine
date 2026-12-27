"""Per-symbol lifecycle and freshness management for Toobit depth snapshots."""
from __future__ import annotations

from threading import RLock

from samer.exchange.order_book import OrderBookSnapshot


class OrderBookStore:
    """Atomic in-memory store; stale or disconnected books are never served."""

    def __init__(self, max_age_ms: int = 5_000):
        if max_age_ms <= 0:
            raise ValueError("max_age_ms must be positive")
        self.max_age_ms = max_age_ms
        self._books: dict[str, OrderBookSnapshot] = {}
        self._lock = RLock()

    def replace(self, snapshot: OrderBookSnapshot) -> None:
        """Atomically replace a symbol book; reject duplicate/older timestamps."""
        with self._lock:
            current = self._books.get(snapshot.symbol)
            if current is not None and snapshot.timestamp_ms <= current.timestamp_ms:
                raise ValueError("Duplicate or out-of-order order book snapshot")
            self._books[snapshot.symbol] = snapshot

    def get(self, symbol: str, now_ms: int) -> OrderBookSnapshot | None:
        """Return only a fresh book; stale entries are evicted on read."""
        with self._lock:
            current = self._books.get(symbol)
            if current is None:
                return None
            age = now_ms - current.timestamp_ms
            if age < -1_000 or age > self.max_age_ms:
                self._books.pop(symbol, None)
                return None
            return current

    def clear(self, symbols: list[str] | tuple[str, ...] | None = None) -> None:
        """Invalidate books on disconnect; None clears every tracked symbol."""
        with self._lock:
            if symbols is None:
                self._books.clear()
            else:
                for symbol in symbols:
                    self._books.pop(symbol, None)

    def symbols(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._books))
