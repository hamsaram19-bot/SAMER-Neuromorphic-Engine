from decimal import Decimal
from types import SimpleNamespace

import pytest

from samer.market.historical_data import HistoricalCandle
from samer.neuromorphic.trade_excursion_diagnostics import (
    evaluate_trade_excursion_diagnostics,
)


def make_stream(count=60):
    candles = []
    records = []
    for index in range(count):
        price = Decimal("100") + Decimal(index) / Decimal("10")
        candles.append(HistoricalCandle(
            asset="TRX", symbol="TRX-SWAP-USDT", interval="15m",
            open_time_ms=index * 900_000,
            open=price, high=price + Decimal("0.3"),
            low=price - Decimal("0.2"), close=price + Decimal("0.1"),
            volume=Decimal("10") if index % 4 else Decimal("20"),
        ))
        score = Decimal("0")
        phase = "OBSERVE"
        if index in (30, 32):
            score, phase = Decimal("0.8"), "CANDIDATE"
        elif index in (31, 33):
            score, phase = Decimal("-0.7"), "CANDIDATE"
        records.append(SimpleNamespace(
            observed_at_ms=(index + 1) * 900_000,
            fusion=SimpleNamespace(score=score),
            gate=SimpleNamespace(phase=phase),
            regime=SimpleNamespace(label="uptrend" if index % 2 else "range"),
            features=SimpleNamespace(return_bps=Decimal("9") if index % 2 else Decimal("3")),
        ))
    return tuple(candles), tuple(records)


def test_diagnostics_separate_direction_delay_horizon_and_cost():
    candles, records = make_stream()
    result = evaluate_trade_excursion_diagnostics(
        candles, records, horizons=(1, 2), delays=(0, 1),
        costs_bps=(Decimal("2"), Decimal("5")),
    )
    assert result["signal_count"] == 4
    assert result["orders_submitted"] is False
    assert result["database_modified"] is False
    assert result["model_promoted"] is False
    assert result["execution_effect"] == "none_shadow_research_only"
    first = result["cost_sensitivity_bps"]["2"]["delay_0_horizon_1"]
    assert first["direction"]["LONG"]["observations"] == 2
    assert first["direction"]["SHORT"]["observations"] == 2
    assert set(result["cost_sensitivity_bps"]) == {"2", "5"}
    assert result["holding_period_comparison"]["beyond_one_candle_horizons"] == [2]
    assert result["early_vs_late_entry"]["definition"].startswith("early=next candle open")


def test_diagnostics_report_mae_and_mfe_as_non_negative_excursions():
    candles, records = make_stream()
    result = evaluate_trade_excursion_diagnostics(
        candles, records, horizons=(2,), delays=(0,),
    )
    groups = result["cost_sensitivity_bps"]["2"]["delay_0_horizon_2"]["direction"]
    for direction in ("LONG", "SHORT"):
        assert Decimal(groups[direction]["average_mae_bps"]) >= 0
        assert Decimal(groups[direction]["average_mfe_bps"]) >= 0


def test_diagnostics_reject_misaligned_streams_and_invalid_parameters():
    candles, records = make_stream()
    with pytest.raises(ValueError, match="equal-length"):
        evaluate_trade_excursion_diagnostics(candles, records[:-1])
    with pytest.raises(ValueError, match="horizons"):
        evaluate_trade_excursion_diagnostics(candles, records, horizons=(2, 1))
    with pytest.raises(ValueError, match="cost"):
        evaluate_trade_excursion_diagnostics(
            candles, records, costs_bps=(Decimal("-1"),),
        )


def test_diagnostics_exclude_signals_without_future_candles():
    candles, records = make_stream()
    records = list(records)
    records[-1] = SimpleNamespace(
        observed_at_ms=60 * 900_000,
        fusion=SimpleNamespace(score=Decimal("0.8")),
        gate=SimpleNamespace(phase="CANDIDATE"),
        regime=SimpleNamespace(label="uptrend"),
        features=SimpleNamespace(return_bps=Decimal("12")),
    )
    result = evaluate_trade_excursion_diagnostics(
        candles, records, horizons=(8,), delays=(1,),
    )
    coverage = result["coverage"]["delay_1_horizon_8"]
    assert coverage["eligible_signals"] == 5
    assert coverage["evaluated"] == 4
    assert coverage["skipped_insufficient_future_data"] == 1
    assert result["coverage"]["total_skipped_across_delay_horizon_pairs"] == 1
