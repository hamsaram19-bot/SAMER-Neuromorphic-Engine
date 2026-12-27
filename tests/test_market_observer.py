from decimal import Decimal

import pytest

from samer.exchange.market_observer import MarketObserver
from samer.exchange.order_book import OrderBookSnapshot
from samer.exchange.order_book_store import OrderBookStore


def snapshot(timestamp=10_000):
    return OrderBookSnapshot(
        symbol="BTC-SWAP-USDT", timestamp_ms=timestamp, version=None,
        bids=((Decimal("100"), Decimal("2")),),
        asks=((Decimal("102"), Decimal("3")),),
    )


def test_observer_returns_metrics_only_for_fresh_stored_book():
    store = OrderBookStore(max_age_ms=1_000)
    store.replace(snapshot())
    observer = MarketObserver(store, depth_levels=1, max_spread_bps="250")
    result = observer.observe("BTC-SWAP-USDT", now_ms=10_500, target_quantity="1")
    assert result is not None
    assert result.mid_price == Decimal("101")
    assert result.buy_estimate is not None and result.buy_estimate.complete


def test_observer_returns_none_for_missing_or_stale_book():
    store = OrderBookStore(max_age_ms=1_000)
    observer = MarketObserver(store)
    assert observer.observe("BTC-SWAP-USDT", now_ms=10_000) is None
    store.replace(snapshot())
    assert observer.observe("BTC-SWAP-USDT", now_ms=11_001) is None
    assert store.symbols() == ()


def test_observer_does_not_mutate_store_or_infer_contract_units():
    store = OrderBookStore()
    store.replace(snapshot())
    observer = MarketObserver(store)
    result = observer.observe("BTC-SWAP-USDT", now_ms=10_000, target_quantity="2")
    assert result is not None
    assert result.bid_quantity == Decimal("2")
    assert result.ask_quantity == Decimal("3")
    assert store.symbols() == ("BTC-SWAP-USDT",)


def test_observer_rejects_invalid_configuration():
    store = OrderBookStore()
    with pytest.raises(ValueError):
        MarketObserver(store, depth_levels=0)
    with pytest.raises(ValueError):
        MarketObserver(store, max_spread_bps="-1")
    with pytest.raises(TypeError):
        MarketObserver(object())
