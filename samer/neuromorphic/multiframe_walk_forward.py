"""Walk-forward scoring for the frozen multi-timeframe shadow signal."""
from __future__ import annotations

from decimal import Decimal
from typing import Iterable

from samer.market.historical_data import HistoricalCandle
from samer.neuromorphic.multiframe_config import MultiFrameConfig
from samer.neuromorphic.multiframe_replay import replay_multiframe_shadow
from samer.neuromorphic.walk_forward import (
    _Trade, WalkForwardConfig, WalkForwardFold, WalkForwardReport, _metrics,
)


def evaluate_multiframe_walk_forward(
    candles: Iterable[HistoricalCandle],
    *,
    round_trip_cost_bps: Decimal = Decimal("10"),
    warmup_bars: int = 32,
    test_window_bars: int = 672,
    signal: MultiFrameConfig = MultiFrameConfig(),
) -> WalkForwardReport:
    events = tuple(candles)
    cost = Decimal(str(round_trip_cost_bps))
    if not cost.is_finite() or cost < 0:
        raise ValueError("round-trip cost must be finite and non-negative")
    if warmup_bars <= 0 or test_window_bars <= 0 or len(events) <= warmup_bars + 1:
        raise ValueError("insufficient observations or invalid fold settings")
    for a, b in zip(events, events[1:]):
        if b.open_time_ms - a.open_time_ms != 900_000:
            raise ValueError("15m walk-forward input must be contiguous")
    if any(item.symbol != events[0].symbol for item in events):
        raise ValueError("walk-forward input must contain one symbol")

    records = replay_multiframe_shadow(events, config=signal)
    all_trades: list[_Trade] = []
    regime_trades: dict[str, list[_Trade]] = {}
    regime_observations: dict[str, int] = {}
    folds: list[WalkForwardFold] = []
    test_start = warmup_bars
    fold_index = 0
    while test_start < len(events) - 1:
        test_end = min(test_start + test_window_bars, len(events) - 1)
        fold_trades: list[_Trade] = []
        for index in range(test_start, test_end):
            record = records[index]
            volatility = record.features.mean_abs_return_15m_bps or Decimal("0")
            regime = "high_volatility" if volatility >= signal.high_volatility_bps else "normal"
            regime_observations[regime] = regime_observations.get(regime, 0) + 1
            if record.gate.phase != "CANDIDATE" or record.fusion.score == 0:
                continue
            forward = (
                (events[index + 1].close - events[index].close)
                / events[index].close * Decimal("10000")
            )
            direction = Decimal("1") if record.fusion.score > 0 else Decimal("-1")
            gross = direction * forward
            trade = _Trade(regime, gross, gross - cost)
            fold_trades.append(trade)
            all_trades.append(trade)
            regime_trades.setdefault(regime, []).append(trade)
        folds.append(WalkForwardFold(
            fold_index, events[test_start].open_time_ms,
            events[test_end - 1].open_time_ms,
            _metrics(test_end - test_start, fold_trades),
        ))
        fold_index += 1
        test_start = test_end

    observations = sum(fold.metrics.observations for fold in folds)
    return WalkForwardReport(
        events[0].symbol, cost,
        "one next 15m candle close-to-close interval",
        _metrics(observations, all_trades), tuple(folds),
        tuple((name, _metrics(regime_observations[name], regime_trades.get(name, [])))
              for name in sorted(regime_observations)),
        (
            "Signals use only current and prior 15m candles; outcomes use the next 15m close.",
            "1h and 4h context uses only fully completed UTC-aligned aggregate bars.",
            "Flow features are close-location x quote-turnover OHLCV proxies, not true aggressor-side trade delta.",
            "Binance USDⓈ-M research archive only; not Toobit data or Toobit execution results.",
            "One-candle holding period; no overlapping positions or portfolio aggregation.",
            "Costs are explicit assumptions; spread, actual fees, slippage, latency and funding are excluded.",
            "Parameters are frozen and not optimized on this dataset; this is a heuristic research experiment.",
        ),
    )
