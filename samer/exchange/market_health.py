"""Generic market-feed freshness and sequence health checks.

Sequence continuity is enforced only when the upstream stream provides a
documented sequence number. This module does not infer sequence semantics.
"""
from __future__ import annotations

from dataclasses import dataclass
import time


@dataclass(frozen=True)
class FeedHealth:
    fresh: bool
    sequence_ok: bool
    age_ms: float | None
    reason: str


class MarketDataHealth:
    def __init__(self, max_age_ms: int = 5_000, future_tolerance_ms: int = 1_000):
        if max_age_ms <= 0 or future_tolerance_ms < 0:
            raise ValueError("Invalid feed health thresholds")
        self.max_age_ms = max_age_ms
        self.future_tolerance_ms = future_tolerance_ms
        self._last_sequence: int | None = None

    def reset(self) -> None:
        self._last_sequence = None

    def observe(
        self,
        source_timestamp_ms: int | None,
        sequence: int | None = None,
        now_ms: int | None = None,
    ) -> FeedHealth:
        now = int(time.time() * 1000) if now_ms is None else now_ms
        age: float | None = None
        if source_timestamp_ms is None:
            fresh = False
            freshness_reason = "missing_source_timestamp"
        else:
            age = float(now - source_timestamp_ms)
            if age < -self.future_tolerance_ms:
                fresh = False
                freshness_reason = "source_timestamp_in_future"
            elif age > self.max_age_ms:
                fresh = False
                freshness_reason = "stale_market_data"
            else:
                fresh = True
                freshness_reason = "fresh"

        sequence_ok = True
        sequence_reason = ""
        if sequence is not None:
            if sequence < 0:
                sequence_ok = False
                sequence_reason = "invalid_sequence"
            elif self._last_sequence is not None and sequence != self._last_sequence + 1:
                sequence_ok = False
                sequence_reason = "sequence_gap_or_replay"
            if sequence_ok:
                self._last_sequence = sequence

        if not sequence_ok:
            reason = sequence_reason
        else:
            reason = freshness_reason
        return FeedHealth(fresh=fresh, sequence_ok=sequence_ok, age_ms=age, reason=reason)
