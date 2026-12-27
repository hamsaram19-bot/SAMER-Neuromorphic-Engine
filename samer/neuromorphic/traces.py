"""Time-decaying bounded evidence traces; no order or risk authority."""
from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class TraceSnapshot:
    value: float
    updated_at_ms: int
    valid: bool
    reason: str


class EvidenceTrace:
    """One bounded evidence trace with exponential time decay."""

    def __init__(self, *, half_life_ms: int = 60_000, bound: float = 1.0) -> None:
        if half_life_ms <= 0 or not math.isfinite(bound) or bound <= 0:
            raise ValueError("half_life_ms and bound must be positive and finite")
        self.half_life_ms = half_life_ms
        self.bound = bound
        self._value = 0.0
        self._updated_at_ms: int | None = None

    @property
    def value(self) -> float:
        return self._value

    def update(self, evidence: float, *, observed_at_ms: int, valid: bool = True) -> TraceSnapshot:
        if not math.isfinite(evidence):
            raise ValueError("evidence must be finite")
        if observed_at_ms < 0:
            raise ValueError("observed_at_ms must be non-negative")
        if self._updated_at_ms is not None and observed_at_ms < self._updated_at_ms:
            return TraceSnapshot(self._value, self._updated_at_ms, False, "out_of_order_observation")
        if not valid:
            # Invalid observations never increase confidence or refresh the trace.
            return TraceSnapshot(self._value, self._updated_at_ms or observed_at_ms, False, "invalid_evidence")
        if self._updated_at_ms is not None:
            elapsed = observed_at_ms - self._updated_at_ms
            self._value *= math.exp(-math.log(2.0) * elapsed / self.half_life_ms)
        self._value = max(-self.bound, min(self.bound, self._value + evidence))
        self._updated_at_ms = observed_at_ms
        return TraceSnapshot(self._value, observed_at_ms, True, "updated")

    def read(self, *, now_ms: int) -> TraceSnapshot:
        if now_ms < 0:
            raise ValueError("now_ms must be non-negative")
        if self._updated_at_ms is None:
            return TraceSnapshot(0.0, now_ms, False, "no_observation")
        if now_ms < self._updated_at_ms:
            return TraceSnapshot(self._value, self._updated_at_ms, False, "clock_regression")
        elapsed = now_ms - self._updated_at_ms
        decayed = self._value * math.exp(-math.log(2.0) * elapsed / self.half_life_ms)
        return TraceSnapshot(decayed, now_ms, True, "decayed_read")
