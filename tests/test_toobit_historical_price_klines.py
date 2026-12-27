import pytest

from samer.exchange.toobit import ToobitAPIError, ToobitReadOnlyClient


class FakeClient(ToobitReadOnlyClient):
    def __init__(self, contracts, response=None):
        super().__init__(base_url="https://example.invalid")
        self.contracts = contracts
        self.response = response if response is not None else {"code": 200, "data": [{"time": 1}]}
        self.request = None

    def eligible_contracts(self):
        return self.contracts

    def _get(self, path, params=None, signed=False):
        self.request = (path, params, signed)
        return self.response


def test_mark_price_klines_uses_contract_symbol_and_documented_endpoint():
    client = FakeClient({"BTC": {"symbol": "BTC-SWAP-USDT"}})
    rows = client.mark_price_klines("BTC", "15m", from_time=100, to_time=200)
    assert rows == [{"time": 1}]
    path, params, signed = client.request
    assert path == "/quote/v1/markPrice/klines"
    assert ("symbol", "BTC-SWAP-USDT") in params
    assert ("from", "100") in params and ("to", "200") in params
    assert ("limit", "2000") in params
    assert signed is False


def test_index_klines_uses_live_contract_index_symbol():
    client = FakeClient({"XAU": {"symbol": "XAU-SWAP-USDT", "index": "XAUUSDT"}})
    client.index_price_klines("XAU", "15m", from_time=100, to_time=200)
    path, params, signed = client.request
    assert path == "/quote/v1/index/klines"
    assert ("symbol", "XAUUSDT") in params
    assert signed is False


def test_index_klines_derives_pair_from_verified_underlying_and_quote_when_index_is_base_only():
    client = FakeClient({"BTC": {
        "symbol": "BTC-SWAP-USDT", "index": "BTC",
        "underlying": "BTC", "quoteAsset": "USDT",
    }})
    client.index_price_klines("BTC", "15m", from_time=100, to_time=200)
    assert ("symbol", "BTCUSDT") in client.request[1]


def test_historical_price_klines_rejects_bad_envelope_and_bad_rows():
    for response in ([], {"code": 500, "data": []}, {"code": 200, "data": [1]}):
        client = FakeClient({"BTC": {"symbol": "BTC-SWAP-USDT"}}, response)
        with pytest.raises(ToobitAPIError):
            client.mark_price_klines("BTC", "15m", from_time=0, to_time=100)


def test_historical_price_klines_validates_bounds_and_allowlist():
    client = FakeClient({"BTC": {"symbol": "BTC-SWAP-USDT"}})
    with pytest.raises(ValueError):
        client.mark_price_klines("DOGE", "15m", from_time=0, to_time=100)
    with pytest.raises(ValueError):
        client.mark_price_klines("BTC", "15m", from_time=101, to_time=100)
    with pytest.raises(ValueError):
        client.mark_price_klines("BTC", "15m", from_time=0, to_time=100, limit=2001)
    with pytest.raises(ToobitAPIError):
        FakeClient({}).mark_price_klines("BTC", "15m", from_time=0, to_time=100)
    with pytest.raises(ToobitAPIError):
        FakeClient({"BTC": {"symbol": "BTC-SWAP-USDT"}}).index_price_klines(
            "BTC", "15m", from_time=0, to_time=100
        )
