"""Chronological walk-forward evaluation for shadow-only signals.

Signals are formed from information available at observation t. Outcomes use
only the next observation's mid-price and are charged an explicit round-trip
cost supplied by the caller. This is a one-observation holding-period study,
not a claim of executable fills or profitability.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable

from samer.exchange.order_book import OrderBookSnapshot
from samer.exchange.order_book_metrics import compute_order_book_metrics
from samer.neuromorphic.replay import ReplayConfig, ReplayRecord, replay_shadow


@dataclass(frozen=True)
class WalkForwardConfig:
    warmup_bars: int = 32
    test_window_bars: int = 32
    round_trip_cost_bps: Decimal = Decimal("0")
    replay: ReplayConfig = ReplayConfig()


@dataclass(frozen=True)
class PerformanceMetrics:
    observations: int
    candidates: int
    candidate_rate: Decimal
    wins: int
    win_rate: Decimal | None
    average_gross_bps: Decimal | None
    average_net_bps: Decimal | None
    total_net_bps: Decimal
    max_drawdown_bps: Decimal


@dataclass(frozen=True)
class WalkForwardFold:
    fold_index: int
    first_test_timestamp_ms: int
    last_test_timestamp_ms: int
    metrics: PerformanceMetrics


@dataclass(frozen=True)
class WalkForwardReport:
    symbol: str
    round_trip_cost_bps: Decimal
    holding_period: str
    metrics: PerformanceMetrics
    folds: tuple[WalkForwardFold, ...]
    by_regime: tuple[tuple[str, PerformanceMetrics], ...]
    limitations: tuple[str, ...]


@dataclass(frozen=True)
class _Trade:
    regime: str
    gross_bps: Decimal
    net_bps: Decimal


def _metrics(observations: int, trades: list[_Trade]) -> PerformanceMetrics:
    count = len(trades)
    wins = sum(1 for trade in trades if trade.net_bps > 0)
    gross = sum((trade.gross_bps for trade in trades), Decimal("0"))
    net_values = [trade.net_bps for trade in trades]
    total = sum(net_values, Decimal("0"))
    equity = Decimal("0")
    peak = Decimal("0")
    max_drawdown = Decimal("0")
    for value in net_values:
        equity += value
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, peak - equity)
    return PerformanceMetrics(
        observations=observations,
        candidates=count,
        candidate_rate=Decimal(count) / Decimal(observations) if observations else Decimal("0"),
        wins=wins,
        win_rate=Decimal(wins) / Decimal(count) if count else None,
        average_gross_bps=gross / Decimal(count) if count else None,
        average_net_bps=total / Decimal(count) if count else None,
        total_net_bps=total,
        max_drawdown_bps=max_drawdown,
    )


def evaluate_walk_forward(
    snapshots: Iterable[OrderBookSnapshot],
    *,
    config: WalkForwardConfig,
) -> WalkForwardReport:
    """Evaluate contiguous out-of-sample windows after a chronological warmup.

    No parameter fitting occurs in this evaluator. Warmup is historical context
    only; all reported trades are from later test windows. A candidate at t is
    scored against t->t+1 mid-price movement, with explicit round-trip cost.
    """
    events = tuple(snapshots)
    cost = Decimal(str(config.round_trip_cost_bps))
    if not cost.is_finite() or cost < 0:
        raise ValueError("round_trip_cost_bps must be finite and non-negative")
    if config.warmup_bars <= 0 or config.test_window_bars <= 0:
        raise ValueError("warmup_bars and test_window_bars must be positive")
    if len(events) < 2:
        raise ValueError("at least two snapshots are required")
    symbol = events[0].symbol
    if any(item.symbol != symbol for item in events):
        raise ValueError("walk-forward input must contain exactly one symbol")
    for previous, current in zip(events, events[1:]):
        if current.timestamp_ms <= previous.timestamp_ms:
            raise ValueError("snapshot timestamps must be strictly increasing")

    mids = tuple(compute_order_book_metrics(item).mid_price for item in events)
    all_trades: list[_Trade] = []
    regime_trades: dict[str, list[_Trade]] = {}
    regime_observations: dict[str, int] = {}
    folds: list[WalkForwardFold] = []
    test_start = config.warmup_bars
    fold_index = 0

    while test_start < len(events) - 1:
        test_end = min(test_start + config.test_window_bars, len(events) - 1)
        # Replaying the prefix prevents any later event from entering feature state.
        records: tuple[ReplayRecord, ...] = replay_shadow(
            events[:test_end + 1], config=config.replay,
        )
        fold_trades: list[_Trade] = []
        for index in range(test_start, test_end):
            record = records[index]
            regime_observations[record.regime.label] = regime_observations.get(record.regime.label, 0) + 1
            if record.gate.phase != "CANDIDATE" or record.fusion.score == 0:
                continue
            forward_return = (mids[index + 1] - mids[index]) / mids[index] * Decimal("10000")
            direction = Decimal("1") if record.fusion.score > 0 else Decimal("-1")
            gross = direction * forward_return
            trade = _Trade(record.regime.label, gross, gross - cost)
            fold_trades.append(trade)
            all_trades.append(trade)
            regime_trades.setdefault(trade.regime, []).append(trade)

        folds.append(WalkForwardFold(
            fold_index=fold_index,
            first_test_timestamp_ms=events[test_start].timestamp_ms,
            last_test_timestamp_ms=events[test_end - 1].timestamp_ms,
            metrics=_metrics(test_end - test_start, fold_trades),
        ))
        fold_index += 1
        test_start = test_end

    evaluated_observations = sum(
        fold.metrics.observations for fold in folds
    )
    return WalkForwardReport(
        symbol=symbol,
        round_trip_cost_bps=cost,
        holding_period="one next-observation interval",
        metrics=_metrics(evaluated_observations, all_trades),
        folds=tuple(folds),
        by_regime=tuple(
            (label, _metrics(regime_observations[label], regime_trades.get(label, [])))
            for label in sorted(regime_observations)
        ),
        limitations=(
            "Signals use current and prior observations only; outcome uses the next observation.",
            "One-interval holding period; no overlapping position or portfolio simulation.",
            "Costs are a caller-supplied round-trip bps assumption, not exchange-verified fees.",
            "Order-book mid-price outcomes are not executable fills; spread, market impact, latency and funding may differ.",
            "No parameter fitting is performed; walk-forward windows measure stability, not learned generalization.",
            "Synthetic fixtures cannot establish real-market profitability.",
        ),
    )
