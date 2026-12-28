from decimal import Decimal
from types import SimpleNamespace

import pytest

from samer.market.historical_data import HistoricalCandle
from samer.neuromorphic.toobit_execution_cost_diagnostics import (
    evaluate_toobit_execution_costs,
)


def make_stream(count=60):
    candles, records = [], []
    for i in range(count):
        p = Decimal("100") + Decimal(i) / Decimal("10")
        candles.append(HistoricalCandle(
            asset="TRX", symbol="TRX-SWAP-USDT", interval="15m",
            open_time_ms=i * 900_000, open=p, high=p + Decimal("0.4"),
            low=p - Decimal("0.3"), close=p + Decimal("0.2"), volume=Decimal("10"),
        ))
        score = Decimal("0.8") if i in (30, 32) else Decimal("-0.7") if i in (31, 33) else Decimal("0")
        records.append(SimpleNamespace(
            observed_at_ms=(i + 1) * 900_000,
            fusion=SimpleNamespace(score=score),
            gate=SimpleNamespace(phase="CANDIDATE" if score else "OBSERVE"),
        ))
    return tuple(candles), tuple(records)


def test_fee_modes_directional_funding_and_score_buckets():
    candles, records = make_stream()
    funding = [
        {"id": "1", "symbol": "TRX-SWAP-USDT", "settleTime": str(32 * 900_000 + 1),
         "settleRate": "0.0001", "period": "8H", "fundingType": 0},
    ]
    result = evaluate_toobit_execution_costs(
        candles, records, funding, horizons=(2,), delays=(0,),
    )
    assert result["signal_count"] == 4
    assert result["round_trip_fee_scenarios_bps"]["taker_open_taker_close"] == "16"
    assert result["round_trip_fee_scenarios_bps"]["maker_open_maker_close"] == "4"
    key = result["cost_sensitivity"]["delay_0_horizon_2"]
    taker = key["taker_open_taker_close"]
    assert taker["direction"]["LONG"]["all"]["observations"] == 2
    assert taker["direction"]["SHORT"]["all"]["observations"] == 2
    assert taker["overall"]["all"]["average_funding_cost_bps"] is not None
    assert result["slippage_policy"]["measured_slippage_available"] is False
    assert result["orders_submitted"] is False


def test_funding_positive_rate_charges_long_and_credits_short():
    candles, records = make_stream()
    # Both directions span the same settlement; positive rate charges longs.
    settle = 31 * 900_000 + 1
    funding = [{"id": "f1", "symbol": "TRX-SWAP-USDT", "settleTime": str(settle),
                "settleRate": "0.001", "period": "8H", "fundingType": 0}]
    result = evaluate_toobit_execution_costs(candles, records, funding, horizons=(2,), delays=(0,))
    groups = result["cost_sensitivity"]["delay_0_horizon_2"]["taker_open_taker_close"]["direction"]
    long_cost = Decimal(groups["LONG"]["all"]["average_funding_cost_bps"])
    short_cost = Decimal(groups["SHORT"]["all"]["average_funding_cost_bps"])
    assert long_cost > 0
    assert short_cost < 0


def test_rejects_mismatched_funding_symbol_duplicate_ids_and_bad_tier():
    candles, records = make_stream()
    with pytest.raises(ValueError, match="different contract"):
        evaluate_toobit_execution_costs(candles, records, [
            {"id": "1", "symbol": "BTC-SWAP-USDT", "settleTime": "1", "settleRate": "0.1"}
        ])
    with pytest.raises(ValueError, match="duplicate"):
        evaluate_toobit_execution_costs(candles, records, [
            {"id": "1", "symbol": "TRX-SWAP-USDT", "settleTime": "1", "settleRate": "0"},
            {"id": "1", "symbol": "TRX-SWAP-USDT", "settleTime": "2", "settleRate": "0"},
        ])
    with pytest.raises(ValueError, match="fee tier"):
        evaluate_toobit_execution_costs(candles, records, [], fee_tier="VIP99")
