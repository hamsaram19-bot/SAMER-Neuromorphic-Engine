import pytest

from samer.exchange.toobit import ToobitAPIError, ToobitReadOnlyClient


class FakeClient(ToobitReadOnlyClient):
    def __init__(self, contracts):
        super().__init__(base_url="https://example.invalid")
        self.contracts = contracts
        self.request = None

    def eligible_contracts(self):
        return self.contracts

    def _get(self, path, params=None, signed=False):
        self.request = (path, params, signed)
        return [[0, "1", "2", "0.5", "1.5", "10"]]


def test_klines_uses_exact_live_metadata_symbol_and_public_endpoint():
    client = FakeClient({"BTC": {"symbol": "BTC-SWAP-USDT"}})
    rows = client.klines("BTC", "1m", start_time=0, end_time=60_000, limit=10)
    assert rows[0][0] == 0
    path, params, signed = client.request
    assert path == "/quote/v1/klines"
    assert ("symbol", "BTC-SWAP-USDT") in params
    assert ("interval", "1m") in params
    assert signed is False


def test_klines_refuses_unverified_or_disallowed_assets():
    with pytest.raises(ToobitAPIError):
        FakeClient({}).klines("XAU", "1m")
    with pytest.raises(ValueError):
        FakeClient({}).klines("DOGE", "1m")


def test_klines_validates_interval_limit_and_time_range():
    client = FakeClient({"BTC": {"symbol": "BTC-SWAP-USDT"}})
    with pytest.raises(ValueError):
        client.klines("BTC", "3m")
    with pytest.raises(ValueError):
        client.klines("BTC", "1m", limit=1001)
    with pytest.raises(ValueError):
        client.klines("BTC", "1m", start_time=2, end_time=1)


def test_klines_rejects_non_array_exchange_response():
    class BadResponse(FakeClient):
        def _get(self, path, params=None, signed=False):
            return {"data": []}
    with pytest.raises(ToobitAPIError):
        BadResponse({"BTC": {"symbol": "BTC-SWAP-USDT"}}).klines("BTC", "1m")
