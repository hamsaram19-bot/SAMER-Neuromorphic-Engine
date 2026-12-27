from dataclasses import replace
from decimal import Decimal

import pytest

from samer.market.historical_data import HistoricalCandle
from samer.market.multiframe_features import extract_multiframe_features
from samer.neuromorphic.multiframe_config import MultiFrameConfig
from samer.neuromorphic.multiframe_replay import replay_multiframe_shadow
from samer.neuromorphic.multiframe_walk_forward import evaluate_multiframe_walk_forward


def make_candles(count=80, *, start=0, step=Decimal("0.12")):
    rows = []
    price = Decimal("100")
    for index in range(count):
        price += step if index % 19 < 15 else -step / Decimal("2")
        # Close near the upper part of each range creates positive close-location
        # pressure; trade count and quote turnover are present as archive fields.
        rows.append(HistoricalCandle(
            asset="BTC", symbol="BTCUSDT", interval="15m",
            open_time_ms=start + index * 900_000,
            open=price - Decimal("0.03"),
            high=price + Decimal("0.05"),
            low=price - Decimal("0.10"),
            close=price,
            volume=Decimal("12") if index % 5 == 0 else Decimal("10"),
            quote_volume=(Decimal("12") if index % 5 == 0 else Decimal("10")) * price,
            trades=100 + index % 7,
        ))
    return tuple(rows)


def test_higher_timeframe_context_uses_only_completed_utc_bars():
    # UTC epoch boundaries prevent partial aggregation from leaking forward.
    data = make_candles(40)
    before_8h = extract_multiframe_features(data[:31])
    at_8h_close = extract_multiframe_features(data[:32])
    assert before_8h.return_1h_bps is not None
    assert before_8h.return_4h_bps is None
    assert at_8h_close.return_4h_bps is not None
    assert at_8h_close.trend_confidence > 0


def test_replay_is_deterministic_causal_and_requires_all_timeframes():
    data = make_candles(80)
    full = replay_multiframe_shadow(data)
    repeated = replay_multiframe_shadow(data)
    assert full == repeated
    assert replay_multiframe_shadow(data[:50]) == full[:50]
    # At 7h45 the second 4h bar is not yet complete.
    assert full[30].features.return_4h_bps is None
    assert full[30].gate.phase == "OBSERVE"
    # 4h context becomes valid only after the 8h boundary close.
    assert full[31].features.return_4h_bps is not None
    assert full[31].features.trend_confidence > 0


def test_flow_is_explicitly_a_bounded_candle_proxy():
    features = extract_multiframe_features(make_candles(40))
    assert Decimal("-1") <= features.flow_pressure_proxy <= Decimal("1")
    assert features.flow_pressure_proxy > 0
    assert features.flow_confidence > 0
    assert "ohlcv_candle_flow_proxy_not_aggressor_delta" in features.reason_codes
    assert features.trade_count_ratio is not None


def test_walk_forward_costs_are_deducted_and_report_is_labeled():
    data = make_candles(80)
    zero = evaluate_multiframe_walk_forward(
        data, round_trip_cost_bps=Decimal("0"), warmup_bars=32, test_window_bars=16,
    )
    costly = evaluate_multiframe_walk_forward(
        data, round_trip_cost_bps=Decimal("5"), warmup_bars=32, test_window_bars=16,
    )
    assert zero.metrics.candidates > 0
    assert zero.metrics.candidates == costly.metrics.candidates
    expected = zero.metrics.total_net_bps - Decimal("5") * zero.metrics.candidates
    assert abs(costly.metrics.total_net_bps - expected) < Decimal("1e-10")
    assert any("not true aggressor-side" in item for item in zero.limitations)
    assert any("not Toobit" in item for item in zero.limitations)


def test_rejects_gaps_and_invalid_config():
    data = make_candles(40)
    broken = (data[0], replace(data[1], open_time_ms=data[1].open_time_ms + 900_000))
    with pytest.raises(ValueError, match="contiguous"):
        replay_multiframe_shadow(broken)
    with pytest.raises(ValueError, match="flow_min_abs_pressure"):
        extract_multiframe_features(data, config=MultiFrameConfig(flow_min_abs_pressure=Decimal("1.2")))
