import hashlib
import json

import pytest

from samer.market.toobit_dataset import load_toobit_15m_dataset


def write_dataset(tmp_path, *, coverage=1_000_000, missing=0, source="toobit_public_usdtm_klines"):
    rows = [
        {"asset":"BTC","symbol":"BTC-SWAP-USDT","interval":"15m","open_time_ms":900000,
         "open":"100","high":"101","low":"99","close":"100","volume":"5",
         "quote_volume":"500","trades":3},
        {"asset":"BTC","symbol":"BTC-SWAP-USDT","interval":"15m","open_time_ms":1800000,
         "open":"100","high":"102","low":"99","close":"101","volume":"6",
         "quote_volume":"606","trades":4},
    ]
    raw = ("".join(json.dumps(row, separators=(",",":")) + "\n" for row in rows)).encode()
    stem = tmp_path / "btc_15m_6mo"
    stem.with_suffix(".jsonl").write_bytes(raw)
    manifest = {
        "source":source,"asset":"BTC","symbol":"BTC-SWAP-USDT","interval":"15m",
        "sha256":hashlib.sha256(raw).hexdigest(),"gaps":[],"candle_count":2,
        "missing_candle_count":missing,"coverage_ppm":coverage,
        "first_open_time_ms":900000,"last_open_time_ms":1800000,
    }
    stem.with_suffix(".manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_loads_complete_hash_verified_toobit_archive(tmp_path):
    write_dataset(tmp_path)
    assert len(load_toobit_15m_dataset(tmp_path, "BTC")) == 2


def test_partial_archive_requires_explicit_opt_in(tmp_path):
    write_dataset(tmp_path, coverage=500_000, missing=2)
    with pytest.raises(ValueError, match="partial"):
        load_toobit_15m_dataset(tmp_path, "BTC")
    assert len(load_toobit_15m_dataset(tmp_path, "BTC", require_complete=False)) == 2


def test_rejects_hash_source_and_gap_mismatches(tmp_path):
    write_dataset(tmp_path, source="binance_vision_usdm_daily_klines")
    with pytest.raises(ValueError, match="source"):
        load_toobit_15m_dataset(tmp_path, "BTC")
    write_dataset(tmp_path)
    path = tmp_path / "btc_15m_6mo.jsonl"
    path.write_text(path.read_text() + "{}\n")
    with pytest.raises(ValueError, match="SHA-256"):
        load_toobit_15m_dataset(tmp_path, "BTC")
