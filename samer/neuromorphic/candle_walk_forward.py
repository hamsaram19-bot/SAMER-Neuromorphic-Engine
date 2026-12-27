"""Walk-forward evaluation for OHLCV-only Binance research candles."""
from __future__ import annotations

from decimal import Decimal
from typing import Iterable

from samer.market.historical_data import HistoricalCandle
from samer.neuromorphic.candle_replay import replay_candles_shadow
from samer.neuromorphic.replay import ReplayConfig
from samer.neuromorphic.walk_forward import (
    _Trade, WalkForwardConfig, WalkForwardFold, WalkForwardReport, _metrics,
)


def evaluate_candle_walk_forward(
    candles: Iterable[HistoricalCandle], *, config: WalkForwardConfig,
) -> WalkForwardReport:
    """Score each shadow candidate against the next candle close-to-close return."""
    events = tuple(candles)
    cost = Decimal(str(config.round_trip_cost_bps))
    if not cost.is_finite() or cost < 0:
        raise ValueError("round_trip_cost_bps must be finite and non-negative")
    if config.warmup_bars <= 0 or config.test_window_bars <= 0:
        raise ValueError("warmup_bars and test_window_bars must be positive")
    if len(events) < 2:
        raise ValueError("at least two candles are required")
    symbol = events[0].symbol
    if any(item.symbol != symbol for item in events):
        raise ValueError("walk-forward input must contain exactly one symbol")
    for previous, current in zip(events, events[1:]):
        if current.open_time_ms <= previous.open_time_ms:
            raise ValueError("candle timestamps must be strictly increasing")
        if current.open_time_ms - previous.open_time_ms != 900_000:
            raise ValueError("15m candle input must be contiguous; gaps are not filled")

    all_trades: list[_Trade] = []
    regime_trades: dict[str, list[_Trade]] = {}
    regime_observations: dict[str, int] = {}
    folds: list[WalkForwardFold] = []
    # Replay is causal: each record consumes only its current and prior candles.
    # A single pass is therefore equivalent to replaying every expanding prefix,
    # while avoiding quadratic work across many folds and cost scenarios.
    records = replay_candles_shadow(events, config=config.replay)
    test_start = config.warmup_bars
    fold_index = 0

    while test_start < len(events) - 1:
        test_end = min(test_start + config.test_window_bars, len(events) - 1)
        fold_trades: list[_Trade] = []
        for index in range(test_start, test_end):
            record = records[index]
            regime_observations[record.regime.label] = regime_observations.get(record.regime.label, 0) + 1
            if record.gate.phase != "CANDIDATE" or record.fusion.score == 0:
                continue
            forward_return = (
                (events[index + 1].close - events[index].close)
                / events[index].close * Decimal("10000")
            )
            direction = Decimal("1") if record.fusion.score > 0 else Decimal("-1")
            gross = direction * forward_return
            trade = _Trade(record.regime.label, gross, gross - cost)
            fold_trades.append(trade)
            all_trades.append(trade)
            regime_trades.setdefault(trade.regime, []).append(trade)
        folds.append(WalkForwardFold(
            fold_index=fold_index,
            first_test_timestamp_ms=events[test_start].open_time_ms,
            last_test_timestamp_ms=events[test_end - 1].open_time_ms,
            metrics=_metrics(test_end - test_start, fold_trades),
        ))
        fold_index += 1
        test_start = test_end

    observations = sum(fold.metrics.observations for fold in folds)
    return WalkForwardReport(
        symbol=symbol,
        round_trip_cost_bps=cost,
        holding_period="one next 15m candle close-to-close interval",
        metrics=_metrics(observations, all_trades),
        folds=tuple(folds),
        by_regime=tuple(
            (label, _metrics(regime_observations[label], regime_trades.get(label, [])))
            for label in sorted(regime_observations)
        ),
        limitations=(
            "Binance USDⓈ-M historical OHLCV research data only; not Toobit market data.",
            "No order book is present; liquidity specialist is disabled by zero confidence, not synthetically populated.",
            "Signals use current and prior candle closes only; outcome uses the next 15m close.",
            "One-candle holding period; no overlapping positions or portfolio-level simulation.",
            "Round-trip costs are explicit sensitivity assumptions, not verified Binance or Toobit fees.",
            "OHLCV close-to-close returns are not executable fills; spread, slippage, latency and funding are excluded.",
            "No parameter fitting is performed; results measure this fixed heuristic, not learned generalization.",
        ),
    )
