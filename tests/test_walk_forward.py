from decimal import Decimal

import pytest

from samer.exchange.order_book import OrderBookSnapshot
from samer.neuromorphic.walk_forward import WalkForwardConfig, evaluate_walk_forward


def snap(ts, mid, bid_qty="8", ask_qty="2"):
    mid = Decimal(mid)
    return OrderBookSnapshot(
        symbol="BTC-SWAP-USDT", timestamp_ms=ts, version=None,
        bids=((mid - Decimal("0.05"), Decimal(bid_qty)),),
        asks=((mid + Decimal("0.05"), Decimal(ask_qty)),),
    )


def events():
    # A deterministic gently rising tape with a few pullbacks.
    prices = ["100", "100.2", "100.4", "100.6", "100.8", "101",
              "101.2", "101.4", "101.6", "101.8", "102", "102.2"]
    return tuple(snap((i + 1) * 1000, price) for i, price in enumerate(prices))


def test_walk_forward_uses_chronological_test_windows():
    report = evaluate_walk_forward(
        events(),
        config=WalkForwardConfig(
            warmup_bars=3, test_window_bars=3,
            round_trip_cost_bps=Decimal("2"),
        ),
    )
    assert report.symbol == "BTC-SWAP-USDT"
    assert len(report.folds) == 3
    assert report.folds[0].first_test_timestamp_ms == 4000
    assert report.folds[0].last_test_timestamp_ms == 6000
    assert report.metrics.observations == 8
    assert report.round_trip_cost_bps == Decimal("2")


def test_cost_is_deducted_from_each_candidate_trade():
    data = events()
    zero = evaluate_walk_forward(
        data, config=WalkForwardConfig(warmup_bars=2, test_window_bars=20,
                                      round_trip_cost_bps=Decimal("0")),
    )
    costly = evaluate_walk_forward(
        data, config=WalkForwardConfig(warmup_bars=2, test_window_bars=20,
                                      round_trip_cost_bps=Decimal("3")),
    )
    assert costly.metrics.candidates == zero.metrics.candidates
    assert costly.metrics.total_net_bps == (
        zero.metrics.total_net_bps - Decimal("3") * zero.metrics.candidates
    )


def test_regime_metrics_are_reported_for_traded_candidates_only():
    report = evaluate_walk_forward(
        events(), config=WalkForwardConfig(warmup_bars=2, test_window_bars=4),
    )
    assert all(metrics.observations >= metrics.candidates for _, metrics in report.by_regime)
    assert sum(metrics.observations for _, metrics in report.by_regime) == report.metrics.observations
    assert all(metrics.candidate_rate == Decimal(metrics.candidates) / Decimal(metrics.observations)
               for _, metrics in report.by_regime)
    assert tuple(label for label, _ in report.by_regime) == tuple(
        sorted(label for label, _ in report.by_regime)
    )


def test_walk_forward_rejects_bad_inputs():
    with pytest.raises(ValueError):
        evaluate_walk_forward(events(), config=WalkForwardConfig(warmup_bars=0))
    with pytest.raises(ValueError):
        evaluate_walk_forward(events(), config=WalkForwardConfig(
            round_trip_cost_bps=Decimal("-1")
        ))
    with pytest.raises(ValueError):
        evaluate_walk_forward((snap(1000, "100"), snap(1000, "101")),
                              config=WalkForwardConfig())
