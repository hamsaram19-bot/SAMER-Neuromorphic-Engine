from decimal import Decimal

import pytest

from samer.market.historical_data import HistoricalCandle
from samer.neuromorphic.candle_diagnostics import (
    PREDECLARED_VARIANTS, evaluate_predeclared_sensitivity,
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
