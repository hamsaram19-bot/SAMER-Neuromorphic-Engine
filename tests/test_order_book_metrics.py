from decimal import Decimal

import pytest

from samer.exchange.order_book import OrderBookSnapshot
from samer.exchange.order_book_metrics import compute_order_book_metrics


def book():
    return OrderBookSnapshot(
        symbol="BTC-SWAP-USDT", timestamp_ms=1000, version=None,
        bids=((Decimal("100"), Decimal("2")), (Decimal("99"), Decimal("3"))),
        asks=((Decimal("102"), Decimal("1")), (Decimal("103"), Decimal("4"))),
    )


def test_mid_spread_and_depth_imbalance_use_decimal():
    result = compute_order_book_metrics(book(), depth_levels=2)
    assert result.mid_price == Decimal("101")
    assert result.spread == Decimal("2")
    assert result.spread_bps == Decimal("2") / Decimal("101") * Decimal("10000")
    assert result.bid_quantity == Decimal("5")
    assert result.ask_quantity == Decimal("5")
    assert result.quantity_imbalance == Decimal("0")


def test_execution_estimates_walk_levels_and_report_vwap_slippage():
    result = compute_order_book_metrics(book(), target_quantity="2")
    assert result.buy_estimate.complete
    assert result.buy_estimate.filled_quantity == Decimal("2")
    assert result.buy_estimate.vwap == Decimal("102.5")
    assert result.sell_estimate.complete
    assert result.sell_estimate.vwap == Decimal("99.5")
    assert result.buy_estimate.slippage_bps > 0
    assert result.sell_estimate.slippage_bps > 0


def test_insufficient_depth_is_not_misreported_as_complete():
    result = compute_order_book_metrics(book(), target_quantity="10")
    assert not result.buy_estimate.complete
    assert not result.sell_estimate.complete
    assert result.buy_estimate.slippage_bps is None
    assert "insufficient_ask_depth_for_target" in result.diagnostics
    assert "insufficient_bid_depth_for_target" in result.diagnostics


def test_wide_spread_and_imbalance_diagnostics():
    snapshot = OrderBookSnapshot(
        symbol="BTC-SWAP-USDT", timestamp_ms=1000, version=None,
        bids=((Decimal("80"), Decimal("20")),),
        asks=((Decimal("120"), Decimal("1")),),
    )
    result = compute_order_book_metrics(snapshot, max_spread_bps="100")
    assert "wide_spread" in result.diagnostics
    assert "high_depth_imbalance" in result.diagnostics


@pytest.mark.parametrize("kwargs", [
    {"depth_levels": 0}, {"target_quantity": "0"},
    {"target_quantity": "-1"}, {"max_spread_bps": "-1"},
])
def test_invalid_metric_inputs_are_rejected(kwargs):
    with pytest.raises(ValueError):
        compute_order_book_metrics(book(), **kwargs)
