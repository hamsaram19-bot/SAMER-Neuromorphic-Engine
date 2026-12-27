from decimal import Decimal

import pytest

from samer.exchange.order_book import OrderBookSnapshot
from samer.exchange.order_book_metrics import compute_order_book_metrics
from samer.market.features import extract_market_features
from samer.market.regime import classify_regime


def metrics(mid_bid="100", mid_ask="102", timestamp=1000):
    snapshot = OrderBookSnapshot(
        symbol="BTC-SWAP-USDT", timestamp_ms=timestamp, version=None,
        bids=((Decimal(mid_bid), Decimal("3")),),
        asks=((Decimal(mid_ask), Decimal("1")),),
    )
    return compute_order_book_metrics(snapshot)


def test_features_are_deterministic_and_use_only_prior_observations():
    first = extract_market_features(metrics(), previous_mid="100",
                                    prior_returns_bps=(Decimal("2"), Decimal("-2")))
    second = extract_market_features(metrics(), previous_mid="100",
                                     prior_returns_bps=(Decimal("2"), Decimal("-2")))
    assert first == second
    assert first.return_bps == Decimal("100")
    assert first.mean_abs_return_bps == Decimal("34.66666666666666666666666667")


def test_first_observation_is_valid_but_has_no_return_or_volatility():
    result = extract_market_features(metrics())
    assert result.valid
    assert result.return_bps is None
    assert result.mean_abs_return_bps is None
    assert "insufficient_history_for_return" in result.reason_codes


def test_history_is_bounded_and_invalid_values_rejected():
    result = extract_market_features(
        metrics(), previous_mid="100",
        prior_returns_bps=tuple(Decimal(i) for i in range(50)), max_history=2,
    )
    assert result.mean_abs_return_bps == Decimal("65.66666666666666666666666667")
    with pytest.raises(ValueError):
        extract_market_features(metrics(), previous_mid="0")
    with pytest.raises(ValueError):
        extract_market_features(metrics(), prior_returns_bps=(Decimal("NaN"),))


def test_regime_unknown_until_history_is_sufficient():
    result = classify_regime(extract_market_features(metrics()))
    assert result.label == "unknown"
    assert not result.valid


def test_regime_labels_are_deterministic():
    up = extract_market_features(metrics(), previous_mid="100")
    assert classify_regime(up, trend_threshold_bps="8", high_volatility_bps="10000").label == "uptrend"
    down_metrics = metrics("102", "104")
    down = extract_market_features(down_metrics, previous_mid="104")
    assert classify_regime(down, trend_threshold_bps="8", high_volatility_bps="10000").label == "downtrend"
