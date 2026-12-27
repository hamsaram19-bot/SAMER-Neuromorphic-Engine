import hashlib
import json
from pathlib import Path

import pytest

from samer.market.dataset_archive import archive_report
from samer.market.historical_data import validate_klines


def make_report():
    rows = [
        [0, "100", "102", "99", "101", "5", 0, "505", 12],
        [60_000, "101", "103", "100", "102", "6", 0, "612", 14],
    ]
    return validate_klines(rows, asset="BTC", symbol="BTC-SWAP-USDT", interval="1m")


def test_archive_writes_data_manifest_and_checksum(tmp_path):
    report = make_report()
    manifest = archive_report(
        report, tmp_path / "btc_1m", source="toobit_public_klines",
        retrieved_at_ms=1234, requested_start_time_ms=0, requested_end_time_ms=60_000,
    )
    data_path = tmp_path / "btc_1m.jsonl"
    manifest_path = tmp_path / "btc_1m.manifest.json"
    assert data_path.exists() and manifest_path.exists()
    assert manifest["candle_count"] == 2
    assert manifest["expected_candle_count"] == 2
    assert manifest["missing_candle_count"] == 0
    assert manifest["coverage_ppm"] == 1_000_000
    assert manifest["sha256"] == hashlib.sha256(data_path.read_bytes()).hexdigest()
    parsed = [json.loads(line) for line in data_path.read_text().splitlines()]
    assert parsed[0]["close"] == "101"
    assert parsed[0]["symbol"] == "BTC-SWAP-USDT"
    assert json.loads(manifest_path.read_text())["source"] == "toobit_public_klines"


def test_archive_refuses_overwrite(tmp_path):
    report = make_report()
    archive_report(report, tmp_path / "btc_1m", source="toobit", retrieved_at_ms=1)
    with pytest.raises(FileExistsError):
        archive_report(report, tmp_path / "btc_1m", source="toobit", retrieved_at_ms=2)


def test_archive_requires_provenance_and_valid_timestamp(tmp_path):
    report = make_report()
    with pytest.raises(ValueError):
        archive_report(report, tmp_path / "one", source="", retrieved_at_ms=1)
    with pytest.raises(ValueError):
        archive_report(report, tmp_path / "two", source="toobit", retrieved_at_ms=-1)


def test_archive_reports_missing_leading_and_trailing_coverage(tmp_path):
    report = make_report()
    manifest = archive_report(
        report, tmp_path / "partial", source="toobit", retrieved_at_ms=3,
        requested_start_time_ms=0, requested_end_time_ms=180_000,
    )
    assert manifest["expected_candle_count"] == 4
    assert manifest["missing_candle_count"] == 2
    assert manifest["coverage_ppm"] == 500_000
