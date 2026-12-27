from dataclasses import replace
from decimal import Decimal

import pytest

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


def test_trade_flow_aggregates_authoritative_aggressor_notional():
    rows = (
        TradePrint(100, Decimal("10"), Decimal("2"), "buy"),
        TradePrint(110, Decimal("10"), Decimal("1"), "sell"),
        TradePrint(120, Decimal("10"), Decimal("1"), "buy"),
        TradePrint(130, Decimal("10"), Decimal("1"), "buy"),
        TradePrint(140, Decimal("10"), Decimal("1"), "sell"),
    )
    window = aggregate_trade_flow(rows, start_ms=100, end_ms=140)
    assert window.buy_notional == Decimal("40")
    assert window.sell_notional == Decimal("20")
    assert window.signed_imbalance == Decimal("1") / Decimal("3")
    evidence = build_trade_flow_evidence(window, observed_at_ms=140)
    assert evidence.channel == "trade_flow"
    assert evidence.value > 0


def test_trade_flow_fails_closed_for_bad_or_insufficient_data():
    with pytest.raises(ValueError, match="insufficient"):
        aggregate_trade_flow((), start_ms=1, end_ms=2)
    with pytest.raises(ValueError, match="authoritative"):
        aggregate_trade_flow(
            tuple(TradePrint(i, Decimal("1"), Decimal("1"), "unknown")
                  for i in range(1, 6)),
            start_ms=1, end_ms=5,
        )
