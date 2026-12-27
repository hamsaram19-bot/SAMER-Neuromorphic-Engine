"""Causal multi-timeframe momentum features for OHLCV research.

All horizons are expressed in base bars (15m in the current research dataset).
The caller must pass only candles preceding the current candle.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Sequence

from samer.market.historical_data import HistoricalCandle


@dataclass(frozen=True)
class TimeframeMomentum:
    horizon_bars: int
    return_bps: Decimal
    normalized_score: Decimal


@dataclass(frozen=True)
class MultiTimeframeSignal:
    components: tuple[TimeframeMomentum, ...]
    score: Decimal
    agreement: Decimal
    available_horizons: tuple[int, ...]


DEFAULT_HORIZONS = ((1, Decimal("0.50"), Decimal("25")),
                    (4, Decimal("0.30"), Decimal("50")),
                    (16, Decimal("0.20"), Decimal("100")))


def _bounded(value: Decimal) -> Decimal:
    return max(Decimal("-1"), min(Decimal("1"), value))


def calculate_multi_timeframe_momentum(
    current: HistoricalCandle,
    prior: Sequence[HistoricalCandle],
    *,
    horizons: tuple[tuple[int, Decimal, Decimal], ...] = DEFAULT_HORIZONS,
) -> MultiTimeframeSignal:
    """Combine 15m/1h/4h-equivalent returns using closed bars only."""
    if any(item.symbol != current.symbol for item in prior):
        raise ValueError("prior candles must match the current symbol")
    if any(a.open_time_ms >= b.open_time_ms for a, b in zip(prior, prior[1:])):
        raise ValueError("prior candles must be strictly chronological")
    if prior and prior[-1].open_time_ms >= current.open_time_ms:
        raise ValueError("prior candles must precede current candle")
    if not horizons or any(
        bars <= 0 or not weight.is_finite() or weight <= 0
        or not scale.is_finite() or scale <= 0
        for bars, weight, scale in horizons
    ):
        raise ValueError("horizons require positive bars, weights and scales")
    if sum((weight for _, weight, _ in horizons), Decimal("0")) <= 0:
        raise ValueError("horizon weights must have a positive sum")

    components = []
    weighted_score = Decimal("0")
    total_weight = Decimal("0")
    signs = []
    for bars, weight, scale in horizons:
        if len(prior) < bars:
            continue
        base = prior[-bars].close
        if not base.is_finite() or base <= 0:
            raise ValueError("base close must be finite and positive")
        ret = (current.close - base) / base * Decimal("10000")
        normalized = _bounded(ret / scale)
        components.append(TimeframeMomentum(bars, ret, normalized))
        weighted_score += normalized * weight
        total_weight += weight
        if normalized != 0:
            signs.append(1 if normalized > 0 else -1)

    score = weighted_score / total_weight if total_weight else Decimal("0")
    agreement = (
        Decimal(sum(1 for sign in signs if sign == (1 if score > 0 else -1)))
        / Decimal(len(signs))
        if signs and score != 0 else Decimal("0")
    )
    return MultiTimeframeSignal(
        tuple(components), _bounded(score), agreement,
        tuple(item.horizon_bars for item in components),
    )
