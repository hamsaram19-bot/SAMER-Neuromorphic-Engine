"""Frozen configuration for the multi-timeframe OHLCV research signal."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class MultiFrameConfig:
    """Predeclared research settings; no optimizer or online fitting."""

    evidence_ttl_ms: int = 900_000
    flow_lookback: int = 32
    flow_min_abs_pressure: Decimal = Decimal("0.08")
    flow_min_volume_ratio: Decimal = Decimal("0.80")
    candidate_threshold: Decimal = Decimal("0.30")
    minimum_confidence: Decimal = Decimal("0.50")
    high_volatility_bps: Decimal = Decimal("25")
    minimum_channels: int = 2
    trend_weight_15m: Decimal = Decimal("0.20")
    trend_weight_1h: Decimal = Decimal("0.30")
    trend_weight_4h: Decimal = Decimal("0.50")
    trend_scale_15m_bps: Decimal = Decimal("20")
    trend_scale_1h_bps: Decimal = Decimal("40")
    trend_scale_4h_bps: Decimal = Decimal("80")

    def validate(self) -> None:
        if self.evidence_ttl_ms <= 0 or self.flow_lookback < 2 or self.minimum_channels < 2:
            raise ValueError("time-to-live, lookback, and minimum channels are invalid")
        decimals = (
            self.flow_min_abs_pressure, self.flow_min_volume_ratio,
            self.candidate_threshold, self.minimum_confidence,
            self.high_volatility_bps, self.trend_weight_15m,
            self.trend_weight_1h, self.trend_weight_4h,
            self.trend_scale_15m_bps, self.trend_scale_1h_bps,
            self.trend_scale_4h_bps,
        )
        if any(not value.is_finite() for value in decimals):
            raise ValueError("multi-timeframe settings must be finite")
        if not 0 <= self.flow_min_abs_pressure <= 1:
            raise ValueError("flow_min_abs_pressure must be between zero and one")
        if self.flow_min_volume_ratio < 0:
            raise ValueError("flow_min_volume_ratio must be non-negative")
        if not 0 <= self.candidate_threshold <= 1 or not 0 <= self.minimum_confidence <= 1:
            raise ValueError("candidate and confidence thresholds must be between zero and one")
        if self.high_volatility_bps < 0:
            raise ValueError("high_volatility_bps must be non-negative")
        if min(self.trend_weight_15m, self.trend_weight_1h, self.trend_weight_4h) <= 0:
            raise ValueError("trend weights must be positive")
        if min(self.trend_scale_15m_bps, self.trend_scale_1h_bps, self.trend_scale_4h_bps) <= 0:
            raise ValueError("trend scales must be positive")
