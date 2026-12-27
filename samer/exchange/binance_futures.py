"""Public read-only Binance USDⓈ-M Futures market-data client."""
from __future__ import annotations

import json
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE_URL = "https://fapi.binance.com"
ASSETS = ("BTC", "ETH", "SOL", "XAU", "TRX")
EXPECTED_CONTRACT_TYPES = {
    "BTC": {"PERPETUAL"}, "ETH": {"PERPETUAL"},
    "SOL": {"PERPETUAL"}, "TRX": {"PERPETUAL"},
    "XAU": {"TRADIFI_PERPETUAL"},
}


class BinanceFuturesAPIError(RuntimeError):
    """Public Binance Futures API failure."""


class BinanceUSDMReadOnlyClient:
    """Expose public market data only; no account or order endpoints exist."""

    def __init__(self, *, base_url: str = BASE_URL, timeout: float = 15.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _get(self, path: str, params: dict[str, object] | None = None):
        query = urlencode({key: str(value) for key, value in (params or {}).items()})
        url = self.base_url + path + (f"?{query}" if query else "")
        request = Request(url, headers={
            "Accept": "application/json",
            "User-Agent": "SAMER-Neuromorphic-Engine/0.1 historical-research",
        }, method="GET")
        try:
            with urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            if exc.code == 429 or exc.code == 418:
                retry_after = exc.headers.get("Retry-After", "unknown")
                raise BinanceFuturesAPIError(
                    f"Binance rate limit response {exc.code}; Retry-After={retry_after}"
                ) from None
            if exc.code >= 500:
                raise BinanceFuturesAPIError(
                    f"Binance server error HTTP {exc.code}; retry later"
                ) from None
            raise BinanceFuturesAPIError(f"Binance HTTP error {exc.code}") from None
        except (URLError, TimeoutError, json.JSONDecodeError):
            raise BinanceFuturesAPIError("Binance request failed or returned invalid JSON") from None

    def server_time(self) -> int:
        result = self._get("/fapi/v1/time")
        if not isinstance(result, dict) or not isinstance(result.get("serverTime"), int):
            raise BinanceFuturesAPIError("invalid Binance server-time response")
        return result["serverTime"]

    def exchange_info(self) -> dict:
        result = self._get("/fapi/v1/exchangeInfo")
        if not isinstance(result, dict) or not isinstance(result.get("symbols"), list):
            raise BinanceFuturesAPIError("invalid Binance exchangeInfo response")
        return result

    def eligible_contracts(self) -> dict[str, dict]:
        """Resolve only currently trading, USDT-margined expected contract types."""
        found: dict[str, dict] = {}
        for item in self.exchange_info()["symbols"]:
            if not isinstance(item, dict):
                continue
            base = item.get("baseAsset")
            if base not in ASSETS:
                continue
            if (item.get("status") != "TRADING"
                    or item.get("quoteAsset") != "USDT"
                    or item.get("marginAsset") != "USDT"
                    or item.get("contractType") not in EXPECTED_CONTRACT_TYPES[base]):
                continue
            symbol = item.get("symbol")
            if not isinstance(symbol, str) or not symbol.endswith("USDT"):
                continue
            found[base] = dict(item)
        return found

    def klines(self, symbol: str, interval: str, *, start_time: int,
               end_time: int, limit: int = 1500) -> list[list[object]]:
        if not isinstance(symbol, str) or not symbol.endswith("USDT"):
            raise ValueError("verified USDT-M symbol is required")
        if interval not in {"15m"}:
            raise ValueError("only the approved 15m research interval is enabled")
        if (not isinstance(start_time, int) or not isinstance(end_time, int)
                or start_time < 0 or end_time < start_time):
            raise ValueError("invalid Binance kline time range")
        if not isinstance(limit, int) or not 1 <= limit <= 1500:
            raise ValueError("Binance kline limit must be between 1 and 1500")
        result = self._get("/fapi/v1/klines", {
            "symbol": symbol, "interval": interval,
            "startTime": start_time, "endTime": end_time, "limit": limit,
        })
        if not isinstance(result, list) or any(
            not isinstance(row, list) or len(row) != 12 for row in result
        ):
            raise BinanceFuturesAPIError("Binance kline response must contain 12-field arrays")
        return result
