from decimal import Decimal

import pytest

from samer.market.historical_data import validate_klines


def row(ts, op="100", high="102", low="99", close="101", volume="5"):
    return [ts, op, high, low, close, volume, 0, "505", 12, "2", "202"]


def test_validates_decimal_ohlcv_and_reports_gaps_without_filling():
    report = validate_klines(
        [row(0), row(60_000), row(180_000)],
        asset="BTC", symbol="BTC-SWAP-USDT", interval="1m",
    )
    assert len(report.candles) == 3
    assert report.candles[0].close == Decimal("101")
    assert report.gaps == ((120_000, 120_000),)
    assert report.first_open_time_ms == 0
    assert report.last_open_time_ms == 180_000


def test_rejects_duplicate_and_out_of_order_timestamps():
    with pytest.raises(ValueError):
        validate_klines([row(0), row(0)], asset="BTC", symbol="BTC-SWAP-USDT", interval="1m")
    with pytest.raises(ValueError):
        validate_klines([row(60_000), row(0)], asset="BTC", symbol="BTC-SWAP-USDT", interval="1m")


@pytest.mark.parametrize("bad", [
    row(0, op="0"), row(0, high="98"), row(0, low="103"),
    row(0, volume="-1"), row(0, close="NaN"),
])
def test_rejects_invalid_ohlcv_values(bad):
    with pytest.raises(ValueError):
        validate_klines([bad], asset="BTC", symbol="BTC-SWAP-USDT", interval="1m")


def test_rejects_unaligned_time_unknown_asset_and_empty_dataset():
    with pytest.raises(ValueError):
        validate_klines([row(1)], asset="BTC", symbol="BTC-SWAP-USDT", interval="1m")
    with pytest.raises(ValueError):
        validate_klines([row(0)], asset="DOGE", symbol="DOGE-SWAP-USDT", interval="1m")
    with pytest.raises(ValueError):
        validate_klines([], asset="BTC", symbol="BTC-SWAP-USDT", interval="1m")
