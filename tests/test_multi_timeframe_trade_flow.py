from dataclasses import replace
from decimal import Decimal

import pytest

from samer.exchange.toobit_ws import parse_toobit_trade_message
from samer.market.historical_data import HistoricalCandle
from samer.neuromorphic.multi_timeframe import calculate_multi_timeframe_momentum
from samer.neuromorphic.trade_flow import (
    TradePrint, aggregate_trade_flow, build_trade_flow_evidence,
)


def make_candle(i, price):
    value = Decimal(str(price))
    return HistoricalCandle(
        asset="BTC", symbol="BTCUSDT", interval="15m",
        open_time_ms=(i + 1) * 900000, open=value, high=value,
        low=value, close=value, volume=Decimal("10"),
    )


def test_multi_timeframe_uses_only_available_prior_closed_bars():
    prior = tuple(make_candle(i, 100 + i) for i in range(16))
    current = make_candle(16, 117)
    result = calculate_multi_timeframe_momentum(current, prior)
    assert result.available_horizons == (1, 4, 16)
    assert result.score > 0
    assert result.agreement == 1


def test_multi_timeframe_rejects_future_or_mixed_symbol_input():
    prior = tuple(make_candle(i, 100 + i) for i in range(4))
    with pytest.raises(ValueError, match="precede"):
        calculate_multi_timeframe_momentum(prior[-1], prior)
    with pytest.raises(ValueError, match="match"):
        calculate_multi_timeframe_momentum(
            make_candle(5, 105), (replace(prior[-1], symbol="ETHUSDT"),)
        )


def test_trade_flow_aggregates_exchange_reported_side_not_aggressor():
    rows = (
        TradePrint(100, Decimal("10"), Decimal("2"), "buy", "1"),
        TradePrint(110, Decimal("10"), Decimal("1"), "sell", "2"),
        TradePrint(120, Decimal("10"), Decimal("1"), "buy", "3"),
        TradePrint(130, Decimal("10"), Decimal("1"), "buy", "4"),
        TradePrint(140, Decimal("10"), Decimal("1"), "sell", "5"),
    )
    window = aggregate_trade_flow(rows, start_ms=100, end_ms=140)
    assert window.buy_notional == Decimal("40")
    assert window.sell_notional == Decimal("20")
    assert window.signed_imbalance == Decimal("1") / Decimal("3")
    evidence = build_trade_flow_evidence(window, observed_at_ms=140)
    assert evidence.channel == "trade_side_flow"
    assert "aggressor_semantics_unverified" in evidence.reason_codes
    assert evidence.value > 0


def test_trade_flow_fails_closed_for_bad_or_insufficient_data():
    with pytest.raises(ValueError, match="insufficient"):
        aggregate_trade_flow((), start_ms=1, end_ms=2)
    with pytest.raises(ValueError, match="documented"):
        aggregate_trade_flow(
            tuple(TradePrint(i, Decimal("1"), Decimal("1"), "unknown")
                  for i in range(1, 6)),
            start_ms=1, end_ms=5,
        )
    with pytest.raises(ValueError, match="unique"):
        aggregate_trade_flow(
            tuple(TradePrint(i, Decimal("1"), Decimal("1"), "buy", "same")
                  for i in range(1, 6)),
            start_ms=1, end_ms=5,
        )


def test_toobit_trade_parser_maps_documented_m_flag_without_aggressor_claim():
    message = {
        "symbol": "BTC-SWAP-USDT",
        "topic": "trade",
        "data": [
            {"v": "1001", "t": 100, "p": "10.5", "q": "2", "m": True},
            {"v": "1002", "t": "110", "p": "10.6", "q": "1.5", "m": False},
        ],
    }
    parsed = parse_toobit_trade_message(
        message, expected_symbols={"BTC-SWAP-USDT"},
    )
    assert parsed[0].trade_side == "buy"
    assert parsed[1].trade_side == "sell"
    assert parsed[0].exchange_reference == "1001"
    assert parsed[1].timestamp_ms == 110


@pytest.mark.parametrize("bad_row", [
    {"v": "1", "t": 1, "p": "1", "q": "1", "m": 1},
    {"v": "1", "t": 1, "p": "NaN", "q": "1", "m": True},
    {"v": "1", "t": 1, "p": "1", "q": "-1", "m": True},
])
def test_toobit_trade_parser_rejects_invalid_fields(bad_row):
    with pytest.raises(ValueError):
        parse_toobit_trade_message(
            {"symbol": "BTC-SWAP-USDT", "topic": "trade", "data": [bad_row]}
        )


def test_toobit_trade_parser_rejects_wrong_topic_and_symbol_but_preserves_opaque_v():
    with pytest.raises(ValueError, match="topic"):
        parse_toobit_trade_message({"topic": "realtimes", "symbol": "BTC", "data": []})
    with pytest.raises(ValueError, match="not subscribed"):
        parse_toobit_trade_message(
            {"topic": "trade", "symbol": "ETH", "data": []},
            expected_symbols={"BTC"},
        )
    row = {"v": "opaque", "t": 1, "p": "1", "q": "1", "m": True}
    parsed = parse_toobit_trade_message(
        {"topic": "trade", "symbol": "BTC", "data": [row, row]}
    )
    assert parsed[0].exchange_reference == "opaque"
    assert parsed[1].exchange_reference == "opaque"
