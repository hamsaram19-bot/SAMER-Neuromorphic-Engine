import hashlib
import json

import pytest

from samer.market.incremental_toobit_archive import update_toobit_incremental_archive


def row(ts, close="101"):
    return [ts, "100", "102", "99", close, "5", 0, "505", 12]


class FakeClient:
    def __init__(self, pages):
        self.pages = list(pages)
        self.calls = []

    def eligible_contracts(self):
        return {"BTC": {"symbol": "BTC-SWAP-USDT"}}

    def klines(self, asset, interval, *, start_time=None, end_time=None, limit=1000):
        self.calls.append((asset, interval, start_time, end_time, limit))
        return self.pages.pop(0) if self.pages else []


def test_bootstrap_then_append_is_atomic_and_idempotent(tmp_path):
    base = tmp_path / "btc_1m_rolling"
    client = FakeClient([
        [row(60_000), row(120_000), row(180_000)],
        [row(240_000), row(300_000)],
    ])
    first = update_toobit_incremental_archive(
        client, asset="BTC", interval="1m", archive_base=base,
        retrieved_at_ms=240_000, bootstrap_candles=3,
    )
    assert first["status"] == "bootstrapped"
    assert first["candle_count"] == 3
    assert first["coverage_ppm"] == 1_000_000

    second = update_toobit_incremental_archive(
        client, asset="BTC", interval="1m", archive_base=base,
        retrieved_at_ms=360_000, bootstrap_candles=3,
    )
    assert second["status"] == "appended"
    assert second["candle_count"] == 5
    assert second["appended_count"] == 2
    assert second["coverage_ppm"] == 1_000_000

    third = update_toobit_incremental_archive(
        client, asset="BTC", interval="1m", archive_base=base,
        retrieved_at_ms=360_000, bootstrap_candles=3,
    )
    assert third["status"] == "up_to_date"
    assert third["candle_count"] == 5
    assert len(client.calls) == 2

    manifest_path = tmp_path / "btc_1m_rolling.manifest.json"
    manifest = json.loads(manifest_path.read_text())
    data_path = tmp_path / manifest["data_file"]
    assert hashlib.sha256(data_path.read_bytes()).hexdigest() == manifest["sha256"]
    assert manifest["history_is_complete_since_requested_start"] is True


def test_refuses_to_append_gap_or_partial_catchup(tmp_path):
    base = tmp_path / "btc_1m_rolling"
    client = FakeClient([[row(60_000), row(120_000), row(180_000)], [row(300_000)]])
    update_toobit_incremental_archive(
        client, asset="BTC", interval="1m", archive_base=base,
        retrieved_at_ms=240_000, bootstrap_candles=3,
    )
    with pytest.raises(ValueError, match="every expected candle"):
        update_toobit_incremental_archive(
            client, asset="BTC", interval="1m", archive_base=base,
            retrieved_at_ms=360_000, bootstrap_candles=3,
        )


def test_rejects_tampered_generation_before_update(tmp_path):
    base = tmp_path / "btc_1m_rolling"
    client = FakeClient([[row(60_000), row(120_000), row(180_000)]])
    update_toobit_incremental_archive(
        client, asset="BTC", interval="1m", archive_base=base,
        retrieved_at_ms=240_000, bootstrap_candles=3,
    )
    manifest = json.loads((tmp_path / "btc_1m_rolling.manifest.json").read_text())
    (tmp_path / manifest["data_file"]).write_text("tampered\n")
    with pytest.raises(ValueError, match="SHA-256"):
        update_toobit_incremental_archive(
            client, asset="BTC", interval="1m", archive_base=base,
            retrieved_at_ms=300_000, bootstrap_candles=3,
        )


def test_requires_verified_linear_contract_metadata(tmp_path):
    class MissingContract(FakeClient):
        def eligible_contracts(self):
            return {}

    with pytest.raises(ValueError, match="contract metadata"):
        update_toobit_incremental_archive(
            MissingContract([]), asset="BTC", interval="1m",
            archive_base=tmp_path / "missing", retrieved_at_ms=240_000,
        )



def test_two_month_bootstrap_paginates_in_safe_api_pages(tmp_path):
    base = tmp_path / "btc_1m_rolling"
    step = 60_000
    first = [row(ts * step) for ts in range(2, 1002)]
    second = [row(ts * step) for ts in range(1002, 2002)]
    third = [row(ts * step) for ts in range(2002, 2004)]
    client = FakeClient([first, second, third])

    result = update_toobit_incremental_archive(
        client, asset="BTC", interval="1m", archive_base=base,
        retrieved_at_ms=2004 * step, bootstrap_candles=2002, page_limit=1000,
    )

    assert result["status"] == "bootstrapped"
    assert result["candle_count"] == 2002
    assert result["first_open_time_ms"] == 2 * step
    assert result["last_open_time_ms"] == 2003 * step
    assert result["history_is_complete_since_requested_start"] is True
    assert [call[2] for call in client.calls] == [2 * step, 1002 * step, 2002 * step]
