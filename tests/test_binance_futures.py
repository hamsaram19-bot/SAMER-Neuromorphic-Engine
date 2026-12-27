import pytest

from samer.exchange.binance_futures import (
    BinanceFuturesAPIError, BinanceUSDMReadOnlyClient,
)


class FakeClient(BinanceUSDMReadOnlyClient):
    def __init__(self, info):
        super().__init__(base_url="https://example.invalid")
        self.info = info
        self.request = None
    def exchange_info(self):
        return self.info
    def _get(self, path, params=None):
        self.request = (path, params)
        return [[0, "100", "102", "99", "101", "5", 899999, "505", 12, "2", "202", "0"]]


def test_contract_filter_requires_status_quote_margin_and_expected_type():
    info = {"symbols": [
        {"symbol":"BTCUSDT","baseAsset":"BTC","quoteAsset":"USDT","marginAsset":"USDT","contractType":"PERPETUAL","status":"TRADING"},
        {"symbol":"ETHUSDT","baseAsset":"ETH","quoteAsset":"USDT","marginAsset":"USDT","contractType":"PERPETUAL","status":"BREAK"},
        {"symbol":"SOLUSDT","baseAsset":"SOL","quoteAsset":"USDT","marginAsset":"BUSD","contractType":"PERPETUAL","status":"TRADING"},
        {"symbol":"XAUUSDT","baseAsset":"XAU","quoteAsset":"USDT","marginAsset":"USDT","contractType":"TRADIFI_PERPETUAL","status":"TRADING"},
        {"symbol":"TRXUSDT","baseAsset":"TRX","quoteAsset":"USDT","marginAsset":"USDT","contractType":"CURRENT_QUARTER","status":"TRADING"},
    ]}
    found = FakeClient(info).eligible_contracts()
    assert set(found) == {"BTC", "XAU"}


def test_kline_request_uses_public_usdm_endpoint_and_bounds():
    client = FakeClient({"symbols":[]})
    rows = client.klines("BTCUSDT", "15m", start_time=0, end_time=900000, limit=1500)
    assert len(rows) == 1
    assert client.request[0] == "/fapi/v1/klines"
    assert client.request[1] == {
        "symbol":"BTCUSDT", "interval":"15m",
        "startTime":0, "endTime":900000, "limit":1500,
    }
    with pytest.raises(ValueError):
        client.klines("BTCUSDT", "1m", start_time=0, end_time=1)
    with pytest.raises(ValueError):
        client.klines("BTCUSDT", "15m", start_time=0, end_time=1, limit=1501)
    with pytest.raises(ValueError):
        client.klines("BTCUSDT-PERP", "15m", start_time=0, end_time=900000)


def test_kline_rejects_malformed_response():
    class Bad(FakeClient):
        def _get(self, path, params=None):
            return [[0, 1]]
    with pytest.raises(BinanceFuturesAPIError):
        Bad({"symbols":[]}).klines("BTCUSDT","15m",start_time=0,end_time=900000)
