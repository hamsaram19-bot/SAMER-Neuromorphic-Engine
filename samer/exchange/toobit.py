"""Read-only Toobit USDT-M REST client. No order methods are exposed."""
from __future__ import annotations
import hashlib
import hmac
import json
import time
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE_URL = "https://api.toobit.com"
ALLOWED_ASSETS = {"BTC", "ETH", "SOL", "XAU", "TRX"}

class ToobitAPIError(RuntimeError):
    pass

def sign_query(secret: str, params: list[tuple[str, str]]) -> str:
    payload = urlencode(params)
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()

def validate_contract_quantity(contract: dict, quantity: str | Decimal) -> bool:
    """Validate contracts against underlying minQty/stepSize and minTradePrecision."""
    try:
        qty = Decimal(str(quantity))
        multiplier = Decimal(str(contract["contractMultiplier"]))
        precision = Decimal(str(contract["minTradePrecision"]))
        filters = {f.get("filterType"): f for f in contract.get("filters", [])}
        lot = filters["LOT_SIZE"]
        minimum = Decimal(str(lot["minQty"]))
        step = Decimal(str(lot["stepSize"]))
        underlying = qty * multiplier
        if qty <= 0 or multiplier <= 0 or precision <= 0:
            return False
        if underlying < minimum or step <= 0 or underlying % step != 0:
            return False
        return qty % precision == 0
    except (KeyError, ValueError, TypeError, InvalidOperation, ArithmeticError):
        return False

class ToobitReadOnlyClient:
    def __init__(self, api_key: str | None = None, api_secret: str | None = None,
                 base_url: str = BASE_URL, timeout: float = 10.0):
        self.api_key = api_key
        self.api_secret = api_secret
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _get(self, path: str, params: list[tuple[str, str]] | None = None,
             signed: bool = False):
        pairs = list(params or [])
        headers = {"Accept": "application/json", "User-Agent": "SAMER-Neuromorphic-Engine/0.1"}
        if signed:
            if not self.api_key or not self.api_secret:
                raise ToobitAPIError("API credentials are required for this read-only endpoint")
            pairs.extend([("timestamp", str(int(time.time() * 1000))), ("recvWindow", "5000")])
            headers["X-BB-APIKEY"] = self.api_key
            pairs.append(("signature", sign_query(self.api_secret, pairs)))
        url = self.base_url + path
        if pairs:
            url += "?" + urlencode(pairs)
        request = Request(url, headers=headers, method="GET")
        try:
            with urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            if exc.code == 429:
                raise ToobitAPIError("Toobit rate limit (429); back off until reset header") from None
            if exc.code >= 500:
                raise ToobitAPIError("Toobit server error; request status may be unknown") from None
            raise ToobitAPIError(f"Toobit HTTP error: {exc.code}") from None
        except (URLError, TimeoutError, json.JSONDecodeError):
            raise ToobitAPIError("Toobit request failed or returned invalid JSON") from None

    def server_time(self) -> int:
        result = self._get("/api/v1/time")
        return int(result["serverTime"])

    def exchange_info(self) -> dict:
        return self._get("/api/v1/exchangeInfo")

    def eligible_contracts(self) -> dict[str, dict]:
        info = self.exchange_info()
        eligible = {}
        for contract in info.get("contracts", []):
            asset = contract.get("underlying")
            if (asset in ALLOWED_ASSETS and contract.get("status") == "TRADING"
                    and contract.get("quoteAsset") == "USDT"
                    and contract.get("inverse") is False):
                eligible[asset] = contract
        return eligible

    def klines(self, asset: str, interval: str, *, start_time: int | None = None,
               end_time: int | None = None, limit: int = 1000):
        """Fetch public USDT-M candles for a live-metadata-verified allowlisted asset."""
        allowed_intervals = {"1m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "12h", "1d", "1w", "1M"}
        if asset not in ALLOWED_ASSETS:
            raise ValueError("asset is not in the configured allowlist")
        if interval not in allowed_intervals:
            raise ValueError("unsupported Toobit kline interval")
        if not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("kline limit must be between 1 and 1000")
        if start_time is not None and start_time < 0:
            raise ValueError("start_time must be non-negative")
        if end_time is not None and end_time < 0:
            raise ValueError("end_time must be non-negative")
        if start_time is not None and end_time is not None and start_time > end_time:
            raise ValueError("start_time must not exceed end_time")

        contract = self.eligible_contracts().get(asset)
        symbol = contract.get("symbol") if contract else None
        if not symbol:
            raise ToobitAPIError(f"No active linear USDT-M contract verified for {asset}")
        params = [("symbol", symbol), ("interval", interval), ("limit", str(limit))]
        if start_time is not None:
            params.append(("startTime", str(start_time)))
        if end_time is not None:
            params.append(("endTime", str(end_time)))
        result = self._get("/quote/v1/klines", params)
        if not isinstance(result, list):
            raise ToobitAPIError("Toobit kline response must be a JSON array")
        return result

    def balances(self):
        return self._get("/api/v1/futures/balance", signed=True)

    def positions(self):
        return self._get("/api/v1/futures/positions", signed=True)

    def open_orders(self):
        return self._get("/api/v1/futures/openOrders", signed=True)

    def account_snapshot(self) -> dict:
        return {"balances": self.balances(), "positions": self.positions(),
                "open_orders": self.open_orders()}
