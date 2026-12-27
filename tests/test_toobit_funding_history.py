import json

import pytest

from samer.exchange.toobit import ToobitAPIError, ToobitReadOnlyClient
from scripts.collect_toobit_funding_history import collect_asset


def test_funding_history_client_uses_public_endpoint_and_verified_symbol(monkeypatch):
    client = ToobitReadOnlyClient()
    monkeypatch.setattr(client, "eligible_contracts", lambda: {
        "BTC": {"symbol": "BTC-SWAP-USDT"},
    })
    seen = {}

    def fake_get(path, params):
        seen["path"] = path
        seen["params"] = params
        return [{
            "id": "10", "symbol": "BTC-SWAP-USDT", "settleTime": "3600000",
            "settleRate": "0.001", "period": "8H", "fundingType": 0,
        }]

    monkeypatch.setattr(client, "_get", fake_get)
    rows = client.funding_rate_history("BTC", from_id=11, limit=1000)
    assert rows[0]["id"] == "10"
    assert seen["path"] == "/api/v1/futures/historyFundingRate"
    assert ("fromId", "11") in seen["params"]
    assert ("symbol", "BTC-SWAP-USDT") in seen["params"]


def test_funding_history_client_rejects_mismatched_contract(monkeypatch):
    client = ToobitReadOnlyClient()
    monkeypatch.setattr(client, "eligible_contracts", lambda: {
        "BTC": {"symbol": "BTC-SWAP-USDT"},
    })
    monkeypatch.setattr(client, "_get", lambda *args: [{
        "id": "1", "symbol": "ETH-SWAP-USDT", "settleTime": "3600000",
        "settleRate": "0.001", "period": "8H", "fundingType": 0,
    }])
    with pytest.raises(ToobitAPIError, match="mismatched"):
        client.funding_rate_history("BTC")


class FakeFundingClient:
    def __init__(self, *, mark_time=3_600_000):
        self.mark_time = mark_time

    def eligible_contracts(self):
        return {"BTC": {"symbol": "BTC-SWAP-USDT"}}

    def funding_rate_history(self, asset, *, from_id=None, limit=1000):
        return [
            {"id":"102","symbol":"BTC-SWAP-USDT","settleTime":"3600000",
             "settleRate":"-0.002","period":"8H","fundingType":1},
            {"id":"101","symbol":"BTC-SWAP-USDT","settleTime":"3600000",
             "settleRate":"0.001","period":"8H","fundingType":0},
        ]

    def mark_price_klines(self, asset, interval, *, from_time, to_time, limit=2000):
        assert interval == "1h"
        rows = [
            {"symbol":"BTC-SWAP-USDT","time":0,"open":"100","high":"101","low":"99","close":"100.5"},
            {"symbol":"BTC-SWAP-USDT","time":self.mark_time,"open":"100","high":"101","low":"99","close":"100.5"},
        ]
        if self.mark_time != 7_200_000:
            rows.append({"symbol":"BTC-SWAP-USDT","time":7_200_000,"open":"100","high":"101","low":"99","close":"100.5"})
        return rows


def test_collector_matches_funding_and_mark_price_and_preserves_same_time_records(tmp_path):
    manifest = collect_asset(
        FakeFundingClient(), "BTC", 0, 7_200_000, tmp_path,
    )
    assert manifest["record_count"] == 2
    assert manifest["unique_settlement_count"] == 1
    assert manifest["funding_types"] == {"0": 1, "1": 1}
    rows = [json.loads(x) for x in (tmp_path / "btc_funding.jsonl").read_text().splitlines()]
    assert [row["funding_type"] for row in rows] == [0, 1]
    assert all(row["mark_price"] == "100" for row in rows)
    assert (tmp_path / "btc_funding.jsonl.manifest.json").exists()


def test_collector_fails_closed_when_exact_mark_price_is_missing(tmp_path):
    with pytest.raises(ValueError, match="no exact 1h mark-price"):
        collect_asset(
            FakeFundingClient(mark_time=7_200_000), "BTC", 0, 7_200_000, tmp_path,
        )
    assert not (tmp_path / "btc_funding.jsonl").exists()
