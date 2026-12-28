from decimal import Decimal
from types import SimpleNamespace

import pytest

from samer.market.historical_data import HistoricalCandle
from samer.neuromorphic.adaptive_exit_simulation import (
    evaluate_adaptive_exit_policies,
)


def stream(count=45, signal_indices=(30, 32), negative_indices=(), spike_index=None, stop_index=None, gap_index=None):
    candles, records = [], []
    for i in range(count):
        price = Decimal("96") if i == gap_index else Decimal("100")
        high = price + (Decimal("3") if i == spike_index else Decimal("1"))
        low = price - (Decimal("5") if i == stop_index else Decimal("1"))
        candles.append(HistoricalCandle(
            asset="TRX", symbol="TRX-SWAP-USDT", interval="15m",
            open_time_ms=i * 900_000, open=price,
            high=high, low=low,
            close=price + Decimal("0.1"), volume=Decimal("10"),
        ))
        score = (Decimal("-0.8") if i in negative_indices else Decimal("0.8")) if i in signal_indices or i in negative_indices else Decimal("0")
        records.append(SimpleNamespace(
            observed_at_ms=(i + 1) * 900_000,
            fusion=SimpleNamespace(score=score),
            gate=SimpleNamespace(phase="CANDIDATE" if i in signal_indices or i in negative_indices else "OBSERVE"),
        ))
    return tuple(candles), tuple(records)


def test_exit_simulation_is_read_only_and_compares_all_policies():
    candles, records = stream()
    result = evaluate_adaptive_exit_policies(candles, records)
    assert result["signal_count"] == 2
    assert set(result["policies"]) == {
        "fixed_8bar", "atr_stop_1_5", "atr_bracket_1_0x1_5",
        "staged_50pct_1r_trailing",
    }
    assert result["safety"]["orders_submitted"] is False
    assert result["safety"]["database_modified"] is False
    assert result["safety"]["model_promoted"] is False


def test_staged_exit_records_partial_profit_and_adverse_funding_only():
    candles, records = stream(signal_indices=(30,), spike_index=31)
    events = [
        {"symbol": "TRX-SWAP-USDT", "settleTime": 31 * 900_000 + 1,
         "settleRate": "0.001", "id": "fund-1"},
        {"symbol": "TRX-SWAP-USDT", "settleTime": 32 * 900_000 + 1,
         "settleRate": "-0.001", "id": "fund-2"},
    ]
    result = evaluate_adaptive_exit_policies(
        candles, records, events, policies=("staged_50pct_1r_trailing",),
    )
    report = result["policies"]["staged_50pct_1r_trailing"]["overall"]["maker_maker"]
    assert report["trades"] == 1
    assert report["partial_exit_trades"] == 1
    assert Decimal(report["average_funding_cost_bps"]) > 0
    assert result["safety"]["execution_effect"] == "none_research_only"


def test_rejects_bad_streams_and_unknown_policy():
    candles, records = stream()
    with pytest.raises(ValueError, match="equal-length"):
        evaluate_adaptive_exit_policies(candles, records[:-1])
    with pytest.raises(ValueError, match="unknown"):
        evaluate_adaptive_exit_policies(candles, records, policies=("magic",))


def test_same_bar_stop_and_target_uses_conservative_stop_first():
    candles, records = stream(signal_indices=(30,), spike_index=31, stop_index=31)
    result = evaluate_adaptive_exit_policies(
        candles, records, policies=("atr_bracket_1_0x1_5",),
    )
    report = result["policies"]["atr_bracket_1_0x1_5"]["overall"]["maker_maker"]
    assert report["exit_reasons"] == {"stop": 1}
    assert Decimal(report["average_gross_bps"]) == Decimal("-200")


def test_stop_gap_fills_at_worse_open_not_stop_trigger():
    candles, records = stream(signal_indices=(30,), stop_index=32, gap_index=32)
    result = evaluate_adaptive_exit_policies(
        candles, records, policies=("atr_stop_1_5",),
    )
    report = result["policies"]["atr_stop_1_5"]["overall"]["maker_maker"]
    assert report["exit_reasons"] == {"stop": 1}
    assert Decimal(report["average_gross_bps"]) == Decimal("-400")


def test_signed_fusion_score_separates_long_and_short_groups():
    candles, records = stream(signal_indices=(30,), negative_indices=(32,))
    result = evaluate_adaptive_exit_policies(candles, records, policies=("fixed_8bar",))
    groups = result["policies"]["fixed_8bar"]["direction"]
    assert groups["LONG"]["maker_maker"]["trades"] == 1
    assert groups["SHORT"]["maker_maker"]["trades"] == 1
