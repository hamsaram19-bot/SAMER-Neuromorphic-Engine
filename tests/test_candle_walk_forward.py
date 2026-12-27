from dataclasses import replace
from decimal import Decimal

import pytest

from samer.market.historical_data import HistoricalCandle
from samer.neuromorphic.candle_replay import replay_candles_shadow
from samer.neuromorphic.candle_walk_forward import evaluate_candle_walk_forward
from samer.neuromorphic.walk_forward import WalkForwardConfig
from samer.neuromorphic.replay import ReplayConfig


def candles():
    prices = [Decimal("100") + Decimal(i) / Decimal("10") for i in range(20)]
    return tuple(HistoricalCandle(
        asset="BTC", symbol="BTCUSDT", interval="15m",
        open_time_ms=(i + 1) * 900000,
        open=price, high=price + Decimal("0.2"), low=price - Decimal("0.2"),
        close=price, volume=Decimal("30") if i % 3 == 1 else Decimal("10"),
    ) for i, price in enumerate(prices))


def test_candle_replay_does_not_fabricate_order_book_and_is_deterministic():
    data = candles()
    first = replay_candles_shadow(data, config=ReplayConfig())
    second = replay_candles_shadow(data, config=ReplayConfig())
    assert first == second
    assert replay_candles_shadow(data[:7], config=ReplayConfig()) == first[:7]
    assert first[1].observed_at_ms == data[1].open_time_ms + 900_000
    assert first[1].fusion.valid
    assert set(first[1].fusion.valid_channels) == {"trend", "volume"}
    assert all(record.features.visible_bid_quantity == 0 for record in first)
    assert all(record.features.visible_ask_quantity == 0 for record in first)
    assert all("ohlcv_only_no_order_book" in record.features.reason_codes for record in first)
    assert all({item.channel for item in record.specialists} == {"trend", "volume"}
               for record in first)
    assert all(set(record.fusion.valid_channels).issubset({"trend", "volume"})
               for record in first)
    assert all(not record.fusion.valid or set(record.fusion.valid_channels) == {"trend", "volume"}
               for record in first)
    assert any(next(item for item in record.specialists if item.channel == "volume").confidence > 0
               for record in first)


def test_candle_walk_forward_uses_contiguous_chronological_folds():
    report = evaluate_candle_walk_forward(
        candles(), config=WalkForwardConfig(warmup_bars=3, test_window_bars=4),
    )
    assert report.symbol == "BTCUSDT"
    assert len(report.folds) == 4
    assert report.metrics.observations == 16
    assert report.holding_period == "one next 15m candle close-to-close interval"
    assert any("not Toobit" in item for item in report.limitations)


def test_cost_is_deducted_from_each_candidate():
    data = candles()
    zero = evaluate_candle_walk_forward(
        data, config=WalkForwardConfig(warmup_bars=3, test_window_bars=20),
    )
    costly = evaluate_candle_walk_forward(
        data, config=WalkForwardConfig(warmup_bars=3, test_window_bars=20,
                                      round_trip_cost_bps=Decimal("2")),
    )
    assert zero.metrics.candidates > 0
    assert costly.metrics.candidates == zero.metrics.candidates
    assert costly.metrics.total_net_bps == zero.metrics.total_net_bps - Decimal("2") * zero.metrics.candidates


def test_rejects_timestamp_gaps_and_mixed_symbols():
    data = candles()
    with pytest.raises(ValueError, match="contiguous"):
        evaluate_candle_walk_forward(
            (data[0], replace(data[1], open_time_ms=data[1].open_time_ms + 900000)),
            config=WalkForwardConfig(),
        )
    with pytest.raises(ValueError, match="exactly one symbol"):
        evaluate_candle_walk_forward(
            (data[0], replace(data[1], symbol="ETHUSDT")),
            config=WalkForwardConfig(),
        )
