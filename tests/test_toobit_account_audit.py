from decimal import Decimal

import pytest

from samer.exchange.toobit import ToobitAPIError
from samer.exchange.toobit_account_audit import ToobitAccountAuditClient


class FakeAuditClient(ToobitAccountAuditClient):
    def __init__(self, response):
        super().__init__(api_key="test-key", api_secret="test-secret")
        self.response = response
        self.calls = []

    def eligible_contracts(self):
        return {
            "TRX": {"symbol": "TRX-SWAP-USDT"},
            "XAU": {"symbol": "XAU-SWAP-USDT"},
        }

    def _get(self, path, params=None, signed=False):
        self.calls.append((path, params, signed))
        return self.response


def test_reads_account_specific_open_close_maker_taker_rates():
    client = FakeAuditClient({
        "openMakerFee": "0.0002",
        "openTakerFee": "0.0008",
        "closeMakerFee": "0.0002",
        "closeTakerFee": "0.0008",
    })
    result = client.commission_rate("TRX-SWAP-USDT")
    assert result["openMakerFee"] == "0.0002"
    assert result["closeTakerFee"] == "0.0008"
    assert client.calls[0][0] == "/api/v1/futures/commissionRate"
    assert client.calls[0][2] is True


def test_commission_rate_accepts_v2_success_envelope_and_rejects_bad_values():
    client = FakeAuditClient({"code": 200, "data": {
        "openMakerFee": "0.0001", "openTakerFee": "0.0003",
        "closeMakerFee": "0.0001", "closeTakerFee": "0.0003",
    }})
    assert Decimal(client.commission_rate("XAU-SWAP-USDT")["openMakerFee"]) == Decimal("0.0001")

    bad = FakeAuditClient({"openMakerFee": "-0.1", "openTakerFee": "0",
                           "closeMakerFee": "0", "closeTakerFee": "0"})
    with pytest.raises(ToobitAPIError, match="invalid fee rate"):
        bad.commission_rate("TRX-SWAP-USDT")


def test_user_trades_reads_signed_v2_fills_and_checks_symbol():
    rows = [{
        "id": "101", "symbol": "TRX-SWAP-USDT", "price": "0.1", "qty": "100",
        "commissionAsset": "USDT", "commission": "0.002", "makerRebate": "0",
        "realizedPnl": "0.5", "isMaker": True,
    }]
    client = FakeAuditClient({"code": 200, "msg": "success", "data": rows})
    result = client.user_trades("TRX-SWAP-USDT", start_time=1000, end_time=2000, limit=100)
    assert result == rows
    path, params, signed = client.calls[0]
    assert path == "/api/v2/futures/user-trades"
    assert ("category", "USDT") in params
    assert ("startTime", "1000") in params
    assert signed is True


def test_user_trades_rejects_bad_envelope_wrong_symbol_and_invalid_ranges():
    with pytest.raises(ValueError, match="currently verified"):
        FakeAuditClient({"code": 200, "data": []}).user_trades("BTC-SWAP-USDT")

    wrong = FakeAuditClient({"code": 200, "data": [{"symbol": "BTC-SWAP-USDT"}]})
    with pytest.raises(ToobitAPIError, match="different symbol"):
        wrong.user_trades("TRX-SWAP-USDT")

    client = FakeAuditClient({"code": 200, "data": []})
    with pytest.raises(ValueError, match="must not exceed"):
        client.user_trades("TRX-SWAP-USDT", start_time=20, end_time=10)
    with pytest.raises(ValueError, match="limit"):
        client.user_trades("TRX-SWAP-USDT", limit=1001)
