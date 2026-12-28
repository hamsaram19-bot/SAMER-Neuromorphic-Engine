from decimal import Decimal
from types import SimpleNamespace

import pytest

from samer.market.historical_data import HistoricalCandle
from samer.neuromorphic.candle_diagnostics import (
    PREDECLARED_VARIANTS, audit_candidate_thresholds, evaluate_predeclared_sensitivity,
    evaluate_score_threshold_walk_forward,
)


def make_candles(count=100):
    rows = []
    for index in range(count):
        close = Decimal("100") + Decimal(index) / Decimal("10")
        rows.append(HistoricalCandle(
            asset="TRX", symbol="TRX-SWAP-USDT", interval="15m",
            open_time_ms=(index + 1) * 900_000,
            open=close, high=close + Decimal("0.2"),
            low=close - Decimal("0.2"), close=close,
            volume=Decimal("30") if index % 3 == 1 else Decimal("10"),
        ))
    return tuple(rows)


def test_predeclared_sensitivity_reports_all_variants_without_promotion():
    result = evaluate_predeclared_sensitivity(
        make_candles(), costs_bps=(Decimal("2"), Decimal("5")),
        warmup_bars=32, test_window_bars=24,
    )
    assert set(result["variants"]) == set(PREDECLARED_VARIANTS)
    assert result["selection"].startswith("none")
    assert result["model_promotion"] is False
    assert result["execution_effect"] == "none_shadow_research_only"
    assert "candidate_threshold_audit" in result
    assert result["candidate_threshold_audit"]["candidate_count_by_threshold"].keys() == {
        "0.20", "0.25", "0.30", "0.50", "0.60", "0.65", "0.70", "0.80", "0.90", "1.00",
    }
    for variant in result["variants"].values():
        assert set(variant["cost_sensitivity_bps"]) == {"2", "5"}
        two_bps = variant["cost_sensitivity_bps"]["2"]
        five_bps = variant["cost_sensitivity_bps"]["5"]
        assert two_bps["fold_count"] == 3
        assert five_bps["candidates"] == two_bps["candidates"]
        cost_delta = Decimal(two_bps["total_net_bps"]) - Decimal(five_bps["total_net_bps"])
        expected_delta = Decimal("3") * two_bps["candidates"]
        assert abs(cost_delta - expected_delta) < Decimal("1e-20")


def test_predeclared_sensitivity_rejects_empty_data_and_invalid_costs():
    with pytest.raises(ValueError, match="empty"):
        evaluate_predeclared_sensitivity(())
    with pytest.raises(ValueError, match="cost"):
        evaluate_predeclared_sensitivity(make_candles(), costs_bps=(Decimal("-1"),))



def test_candidate_threshold_audit_proves_threshold_changes_selection():
    records = [
        SimpleNamespace(fusion=SimpleNamespace(
            valid=True, score=Decimal("0.18"), confidence=Decimal("0.8"),
        )),
        SimpleNamespace(fusion=SimpleNamespace(
            valid=True, score=Decimal("-0.24"), confidence=Decimal("0.9"),
        )),
        SimpleNamespace(fusion=SimpleNamespace(
            valid=True, score=Decimal("0.28"), confidence=Decimal("0.7"),
        )),
        SimpleNamespace(fusion=SimpleNamespace(
            valid=True, score=Decimal("-0.36"), confidence=Decimal("0.9"),
        )),
        SimpleNamespace(fusion=SimpleNamespace(
            valid=True, score=Decimal("0.29"), confidence=Decimal("0.4"),
        )),
        SimpleNamespace(fusion=SimpleNamespace(
            valid=False, score=Decimal("0.9"), confidence=Decimal("1"),
        )),
    ]
    result = audit_candidate_thresholds(records)
    assert result["eligible_nonzero_scores"] == 4
    assert result["candidate_count_by_threshold"] == {
        "0.20": 3, "0.25": 2, "0.30": 1,
    }
    assert result["score_band_counts"]["(0,0.20)"] == 1
    assert result["score_band_counts"]["(0.20,0.25)"] == 1
    assert result["score_band_counts"]["(0.25,0.30)"] == 1
    assert result["threshold_changes_candidate_count"] is True


def test_candidate_threshold_audit_rejects_unsorted_or_duplicate_thresholds():
    with pytest.raises(ValueError, match="unique and ascending"):
        audit_candidate_thresholds((), thresholds=(Decimal("0.3"), Decimal("0.2")))
    with pytest.raises(ValueError, match="unique and ascending"):
        audit_candidate_thresholds((), thresholds=(Decimal("0.2"), Decimal("0.2")))



def test_candidate_threshold_audit_separates_score_and_confidence_gates():
    records = [
        SimpleNamespace(
            fusion=SimpleNamespace(
                valid=True, score=Decimal("0.62"), confidence=Decimal("0.8"),
                valid_channels=("trend", "volume"),
            ),
            gate=SimpleNamespace(phase="CANDIDATE"),
        ),
        SimpleNamespace(
            fusion=SimpleNamespace(
                valid=True, score=Decimal("-0.70"), confidence=Decimal("0.7"),
                valid_channels=("trend", "volume"),
            ),
            gate=SimpleNamespace(phase="CANDIDATE"),
        ),
        SimpleNamespace(
            fusion=SimpleNamespace(
                valid=True, score=Decimal("0.95"), confidence=Decimal("0.4"),
                valid_channels=("trend", "volume"),
            ),
            gate=SimpleNamespace(phase="OBSERVE"),
        ),
        SimpleNamespace(
            fusion=SimpleNamespace(
                valid=False, score=Decimal("0.99"), confidence=Decimal("1"),
                valid_channels=(),
            ),
            gate=SimpleNamespace(phase="OBSERVE"),
        ),
    ]
    result = audit_candidate_thresholds(
        records,
        thresholds=(Decimal("0.20"), Decimal("0.60"), Decimal("0.65"),
                    Decimal("0.80"), Decimal("1.00")),
    )
    assert result["records"] == 4
    assert result["fusion_valid_nonzero_scores"] == 3
    assert result["eligible_nonzero_scores"] == 2
    assert result["confidence_rejected_count"] == 1
    assert result["candidate_count_by_threshold"] == {
        "0.20": 2, "0.60": 2, "0.65": 1, "0.80": 0, "1.00": 0,
    }
    assert result["candidate_count_by_threshold_without_confidence"] == {
        "0.20": 3, "0.60": 3, "0.65": 2, "0.80": 1, "1.00": 0,
    }
    assert result["absolute_score_quantiles"]["p50"] == "0.70"
    assert result["confidence_quantiles"]["p50"] == "0.7"
    assert result["gate_phase_counts"] == {"CANDIDATE": 2, "OBSERVE": 2}
    assert result["valid_channel_combinations"] == {"trend+volume": 3}
    assert result["threshold_changes_candidate_count"] is True



def test_score_threshold_walk_forward_uses_same_folds_and_reports_cost_sensitivity():
    result = evaluate_score_threshold_walk_forward(
        make_candles(),
        costs_bps=(Decimal("2"), Decimal("5")),
        thresholds=(Decimal("0.25"), Decimal("0.65"), Decimal("0.80")),
        warmup_bars=32,
        test_window_bars=24,
    )
    assert result["method"] == "fixed_score_threshold_grid_on_identical_chronological_walk_forward_folds"
    assert result["selection"].startswith("none")
    assert result["model_promotion"] is False
    assert result["execution_effect"] == "none_shadow_research_only"
    assert result["minimum_confidence_fixed"] == "0.5"
    assert result["volume_surge_ratio_fixed"] == "1.2"
    assert set(result["thresholds"]) == {"0.25", "0.65", "0.80"}

    fold_signatures = []
    for threshold, scenario in result["thresholds"].items():
        two_bps = scenario["cost_sensitivity_bps"]["2"]
        five_bps = scenario["cost_sensitivity_bps"]["5"]
        assert two_bps["fold_count"] == 3
        assert five_bps["fold_count"] == 3
        fold_signatures.append([
            (fold["first_test_open_time_ms"], fold["last_test_open_time_ms"])
            for fold in two_bps["folds"]
        ])
        assert [
            (fold["first_test_open_time_ms"], fold["last_test_open_time_ms"])
            for fold in five_bps["folds"]
        ] == fold_signatures[-1]
        cost_delta = Decimal(two_bps["total_net_bps"]) - Decimal(five_bps["total_net_bps"])
        expected_delta = Decimal("3") * two_bps["candidates"]
        assert abs(cost_delta - expected_delta) < Decimal("1e-20")
    assert all(signature == fold_signatures[0] for signature in fold_signatures)
