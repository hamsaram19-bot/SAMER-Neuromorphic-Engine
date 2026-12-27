"""Causal multi-timeframe and candle-derived flow-proxy features."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Sequence

from samer.market.historical_data import HistoricalCandle
from samer.neuromorphic.multiframe_config import MultiFrameConfig

BAR_MS = 900_000
HOUR_MS = 3_600_000
FOUR_HOUR_MS = 14_400_000


@dataclass(frozen=True)
class MultiFrameFeatures:
    symbol: str
    observed_at_ms: int
    return_15m_bps: Decimal | None
    return_1h_bps: Decimal | None
    return_4h_bps: Decimal | None
    trend_score: Decimal
    trend_confidence: Decimal
    flow_pressure_proxy: Decimal
    flow_confidence: Decimal
    current_volume_ratio: Decimal | None
    trade_count_ratio: Decimal | None
    mean_abs_return_15m_bps: Decimal | None
    valid: bool
    reason_codes: tuple[str, ...]


def _bounded(value: Decimal) -> Decimal:
    return max(Decimal("-1"), min(Decimal("1"), value))


def _return_bps(current: Decimal, previous: Decimal) -> Decimal:
    return (current - previous) / previous * Decimal("10000")


def _quote_turnover(candle: HistoricalCandle) -> Decimal:
    return candle.quote_volume if candle.quote_volume is not None else candle.volume * candle.close


def _close_location(candle: HistoricalCandle) -> Decimal:
    span = candle.high - candle.low
    if span <= 0:
        if candle.close > candle.open:
            return Decimal("1")
        if candle.close < candle.open:
            return Decimal("-1")
        return Decimal("0")
    return _bounded((Decimal("2") * candle.close - candle.high - candle.low) / span)


def _completed_higher_timeframe_return(
    history: Sequence[HistoricalCandle], *, width: int,
) -> Decimal | None:
    """Return of the latest completed UTC-aligned aggregate bar vs its predecessor."""
    if len(history) < width * 2:
        return None
    latest = history[-1]
    end_ms = latest.open_time_ms + BAR_MS
    interval_ms = width * BAR_MS
    if end_ms % interval_ms != 0:
        # The current higher-timeframe bar is incomplete. Use only bars completed
        # before this 15m candle, which means the last full group in the prefix.
        eligible = history[:-1]
    else:
        eligible = history
    if len(eligible) < width * 2:
        return None

    groups: dict[int, list[HistoricalCandle]] = {}
    for candle in eligible[-(width * 2 + width):]:
        bucket = candle.open_time_ms // interval_ms
        groups.setdefault(bucket, []).append(candle)
    complete: list[tuple[int, Decimal]] = []
    for bucket, rows in groups.items():
        rows.sort(key=lambda item: item.open_time_ms)
        if len(rows) != width:
            continue
        if rows[0].open_time_ms != bucket * interval_ms:
            continue
        if rows[-1].open_time_ms != bucket * interval_ms + (width - 1) * BAR_MS:
            continue
        if any(b.open_time_ms - a.open_time_ms != BAR_MS for a, b in zip(rows, rows[1:])):
            continue
        complete.append((bucket, rows[-1].close))
    complete.sort(key=lambda item: item[0])
    if len(complete) < 2 or complete[-1][0] != complete[-2][0] + 1:
        return None
    return _return_bps(complete[-1][1], complete[-2][1])


def extract_multiframe_features(
    history: Sequence[HistoricalCandle],
    *,
    config: MultiFrameConfig = MultiFrameConfig(),
) -> MultiFrameFeatures:
    """Extract features from a chronological prefix ending at the observed candle."""
    config.validate()
    if not history:
        raise ValueError("at least one candle is required")
    current = history[-1]
    if current.interval != "15m":
        raise ValueError("multi-timeframe features require 15m base candles")
    if any(item.symbol != current.symbol or item.asset != current.asset or item.interval != "15m"
           for item in history):
        raise ValueError("history must contain one asset, symbol and 15m interval")
    for previous, item in zip(history, history[1:]):
        if item.open_time_ms - previous.open_time_ms != BAR_MS:
            raise ValueError("15m history must be contiguous and chronological")

    ret_15m = _return_bps(current.close, history[-2].close) if len(history) >= 2 else None
    ret_1h = _completed_higher_timeframe_return(history, width=4)
    ret_4h = _completed_higher_timeframe_return(history, width=16)

    components: list[tuple[Decimal, Decimal]] = []
    for value, weight, scale in (
        (ret_15m, config.trend_weight_15m, config.trend_scale_15m_bps),
        (ret_1h, config.trend_weight_1h, config.trend_scale_1h_bps),
        (ret_4h, config.trend_weight_4h, config.trend_scale_4h_bps),
    ):
        if value is not None:
            components.append((_bounded(value / scale), weight))
    total_weight = sum((weight for _, weight in components), Decimal("0"))
    trend_score = (
        sum((value * weight for value, weight in components), Decimal("0")) / total_weight
        if total_weight else Decimal("0")
    )
    # Require all three timeframes for a full-confidence aligned setup.
    timeframe_coverage = Decimal(len(components)) / Decimal("3")
    directional_agreement = (
        sum((weight for value, weight in components if value == 0 or value * trend_score > 0), Decimal("0"))
        / total_weight if total_weight else Decimal("0")
    )
    trend_confidence = (
        min(Decimal("1"), abs(trend_score) * directional_agreement)
        if len(components) == 3 else Decimal("0")
    )

    flow_rows = history[-config.flow_lookback:]
    total_turnover = sum((_quote_turnover(item) for item in flow_rows), Decimal("0"))
    signed_turnover = sum(
        (_close_location(item) * _quote_turnover(item) for item in flow_rows),
        Decimal("0"),
    )
    flow_pressure = _bounded(signed_turnover / total_turnover) if total_turnover > 0 else Decimal("0")

    previous_rows = history[-(config.flow_lookback + 1):-1]
    previous_turnover = [_quote_turnover(item) for item in previous_rows]
    average_turnover = (
        sum(previous_turnover, Decimal("0")) / Decimal(len(previous_turnover))
        if previous_turnover else Decimal("0")
    )
    current_turnover = _quote_turnover(current)
    volume_ratio = current_turnover / average_turnover if average_turnover > 0 else None

    prior_trades = [item.trades for item in previous_rows if item.trades is not None]
    trade_ratio = None
    if current.trades is not None and prior_trades:
        mean_trades = Decimal(sum(prior_trades)) / Decimal(len(prior_trades))
        if mean_trades > 0:
            trade_ratio = Decimal(current.trades) / mean_trades

    flow_available = (
        total_turnover > 0
        and abs(flow_pressure) >= config.flow_min_abs_pressure
        and volume_ratio is not None
        and volume_ratio >= config.flow_min_volume_ratio
    )
    flow_confidence = (
        min(Decimal("1"), abs(flow_pressure) * Decimal("2"))
        if flow_available else Decimal("0")
    )

    returns = [
        _return_bps(history[i].close, history[i - 1].close)
        for i in range(max(1, len(history) - 32), len(history))
    ]
    mean_abs_return = (
        sum((abs(value) for value in returns), Decimal("0")) / Decimal(len(returns))
        if returns else None
    )
    if mean_abs_return is not None and mean_abs_return >= config.high_volatility_bps:
        trend_confidence *= Decimal("0.5")

    reasons = ["ohlcv_candle_flow_proxy_not_aggressor_delta"]
    if ret_1h is None:
        reasons.append("completed_1h_context_unavailable")
    if ret_4h is None:
        reasons.append("completed_4h_context_unavailable")
    if not flow_available:
        reasons.append("candle_flow_proxy_not_confirmed")
    if current.trades is None:
        reasons.append("trade_count_unavailable")
    return MultiFrameFeatures(
        current.symbol, current.open_time_ms + BAR_MS,
        ret_15m, ret_1h, ret_4h, trend_score, trend_confidence,
        flow_pressure, flow_confidence, volume_ratio, trade_ratio,
        mean_abs_return, True, tuple(reasons),
    )
