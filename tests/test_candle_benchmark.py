from decimal import Decimal
from types import SimpleNamespace

import pytest

from samer.market.historical_data import HistoricalCandle
from samer.neuromorphic.candle_benchmark import (
    ScoredObservation, build_benchmark_observations, score_observations,
    score_observations_by_regime, assess_regime_robustness,
)


def test_score_observations_charges_cost_and_reports_drawdown():
    observations = (
        ScoredObservation("uptrend", 1, Decimal("10")),
        ScoredObservation("downtrend", -1, Decimal("5")),
    )
    result = score_observations(observations, round_trip_cost_bps=Decimal("2"))
    assert result["observations"] == 2
    assert result["wins_after_cost"] == 1
    assert Decimal(result["total_net_bps"]) == Decimal("1")
    assert Decimal(result["max_drawdown_bps"]) == Decimal("7")


def test_score_observations_rejects_invalid_cost_and_signal():
    with pytest.raises(ValueError):
        score_observations((), round_trip_cost_bps=Decimal("-1"))
    with pytest.raises(ValueError):
        score_observations(
            (ScoredObservation("range", 0, Decimal("1")),),
            round_trip_cost_bps=Decimal("0"),
        )


def test_benchmark_signals_use_only_current_and_prior_candles():
    candles = tuple(HistoricalCandle(
        asset="BTC", symbol="BTC-SWAP-USDT", interval="15m",
        open_time_ms=(i + 1) * 900000,
        open=Decimal("100") + i, high=Decimal("101") + i,
        low=Decimal("99") + i, close=Decimal("100") + i,
        volume=Decimal("10"),
    ) for i in range(40))
    records = tuple(SimpleNamespace(
        regime=SimpleNamespace(label="uptrend"),
        gate=SimpleNamespace(phase="CANDIDATE"),
        fusion=SimpleNamespace(score=Decimal("0.5")),
    ) for _ in candles)
    model, baseline = build_benchmark_observations(candles, records)
    assert len(model) == 7
    assert len(baseline) == 7
    assert all(item.signal == 1 for item in model)
    assert all(item.signal == 1 for item in baseline)
    assert all(item.forward_return_bps > 0 for item in model)


def test_benchmark_rejects_mismatched_replay_length():
    with pytest.raises(ValueError, match="lengths"):
        build_benchmark_observations((), (SimpleNamespace(),))


def test_score_observations_by_regime_separates_model_and_baseline():
    model = (
        ScoredObservation("uptrend", 1, Decimal("10")),
        ScoredObservation("downtrend", -1, Decimal("8")),
        ScoredObservation("uptrend", 1, Decimal("-3")),
    )
    baseline = (
        ScoredObservation("uptrend", -1, Decimal("10")),
        ScoredObservation("downtrend", -1, Decimal("8")),
    )
    result = score_observations_by_regime(
        model, baseline, round_trip_cost_bps=Decimal("2"),
    )
    assert set(result) == {"downtrend", "uptrend"}
    assert result["uptrend"]["neuromorphic"]["observations"] == 2
    assert result["uptrend"]["previous_candle_momentum_baseline"]["observations"] == 1
    assert Decimal(result["uptrend"]["neuromorphic"]["total_net_bps"]) == Decimal("3")
    assert Decimal(result["downtrend"]["neuromorphic"]["total_net_bps"]) == Decimal("-10")



def test_assess_regime_robustness_marks_cost_resilient_and_cost_sensitive():
    metrics = {
        "uptrend": {
            "2": {
                "neuromorphic": {"observations": 40, "total_net_bps": "80"},
                "previous_candle_momentum_baseline": {"total_net_bps": "20"},
            },
            "5": {
                "neuromorphic": {"observations": 40, "total_net_bps": "10"},
            },
        },
        "range": {
            "2": {
                "neuromorphic": {"observations": 35, "total_net_bps": "30"},
                "previous_candle_momentum_baseline": {"total_net_bps": "10"},
            },
            "5": {
                "neuromorphic": {"observations": 35, "total_net_bps": "-15"},
            },
        },
        "thin": {
            "2": {
                "neuromorphic": {"observations": 12, "total_net_bps": "50"},
                "previous_candle_momentum_baseline": {"total_net_bps": "0"},
            },
            "5": {
                "neuromorphic": {"observations": 12, "total_net_bps": "20"},
            },
        },
    }
    result = assess_regime_robustness(metrics, min_observations=30)
    assert result["uptrend"]["status"] == "cost_robust_positive"
    assert result["uptrend"]["beats_momentum_baseline_at_2bps"] is True
    assert result["range"]["status"] == "cost_sensitive"
    assert result["thin"]["status"] == "insufficient_sample"
    assert result["uptrend"]["execution_effect"] == "none_shadow_research_only"


def test_assess_regime_robustness_rejects_nonpositive_sample_threshold():
    with pytest.raises(ValueError, match="positive"):
        assess_regime_robustness({}, min_observations=0)
