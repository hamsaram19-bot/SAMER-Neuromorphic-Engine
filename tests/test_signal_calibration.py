from dataclasses import replace
from decimal import Decimal

import pytest

from samer.market.historical_data import HistoricalCandle
from samer.neuromorphic.calibration import (
    CalibrationCandidate, calibrate_shared_config, default_calibration_grid,
)
from samer.neuromorphic.replay import ReplayConfig


def make_series(asset, symbol, count=60):
    out = []
    price = Decimal("100")
    for index in range(count):
        # Repeated directional pulses with volume expansion create deterministic
        # validation data; this is a harness fixture, not market evidence.
        step = Decimal("0.15") if index % 8 < 5 else Decimal("-0.05")
        price += step
        out.append(HistoricalCandle(
            asset=asset, symbol=symbol, interval="15m",
            open_time_ms=(index + 1) * 900000,
            open=price, high=price + Decimal("0.2"),
            low=price - Decimal("0.2"), close=price,
            volume=Decimal("30") if index % 4 == 0 else Decimal("10"),
        ))
    return tuple(out)


def test_grid_is_unique_and_contains_baseline():
    grid = default_calibration_grid()
    assert len({item.replay for item in grid}) == len(grid)
    assert any(item.name == "baseline" and item.replay == ReplayConfig() for item in grid)


def test_calibration_uses_shared_parameters_and_returns_gate_reasons():
    data = {
        "BTC": make_series("BTC", "BTCUSDT"),
        "ETH": make_series("ETH", "ETHUSDT"),
        "SOL": make_series("SOL", "SOLUSDT"),
    }
    baseline = CalibrationCandidate("baseline", ReplayConfig())
    stricter = CalibrationCandidate(
        "strict",
        replace(ReplayConfig(), candidate_threshold=Decimal("0.4")),
    )
    result = calibrate_shared_config(
        data, validation_fraction=Decimal("0.7"),
        validation_cost_bps=Decimal("10"), warmup_bars=5,
        test_window_bars=10, candidates=(baseline, stricter),
    )
    assert result.candidates_evaluated == 2
    assert result.baseline.candidate.name == "baseline"
    assert result.selected.candidate.name in {"baseline", "strict"}
    assert len(result.selected.per_asset) == 3
    assert isinstance(result.passed, bool)


def test_calibration_rejects_too_few_assets_and_invalid_fraction():
    data = {"BTC": make_series("BTC", "BTCUSDT")}
    with pytest.raises(ValueError, match="three independent"):
        calibrate_shared_config(data)
    data = {
        "BTC": make_series("BTC", "BTCUSDT"),
        "ETH": make_series("ETH", "ETHUSDT"),
        "SOL": make_series("SOL", "SOLUSDT"),
    }
    with pytest.raises(ValueError, match="validation_fraction"):
        calibrate_shared_config(data, validation_fraction=Decimal("0.9"))
