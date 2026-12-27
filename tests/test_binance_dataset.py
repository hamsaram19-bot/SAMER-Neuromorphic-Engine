import hashlib
import json

import pytest

from samer.market.binance_dataset import load_binance_15m_dataset


def write_dataset(tmp_path, *, rows=None, manifest_overrides=None):
    rows = rows or [
        {"asset":"BTC","symbol":"BTCUSDT","interval":"15m","open_time_ms":900000,
         "open":"100","high":"101","low":"99","close":"100","volume":"5",
         "quote_volume":"500","trades":3},
        {"asset":"BTC","symbol":"BTCUSDT","interval":"15m","open_time_ms":1800000,
         "open":"100","high":"102","low":"99","close":"101","volume":"6",
         "quote_volume":"606","trades":4},
    ]
    raw = ("".join(json.dumps(row, separators=(",",":")) + "\n" for row in rows)).encode()
    (tmp_path / "btc_15m_6mo.jsonl").write_bytes(raw)
    manifest = {
        "source":"binance_vision_usdm_daily_klines","asset":"BTC","interval":"15m",
        "missing_candle_count":0,"coverage_ppm":1000000,"gaps":[],
        "sha256":hashlib.sha256(raw).hexdigest(),"candle_count":2,
        "expected_candle_count":2,"first_open_time_ms":900000,"last_open_time_ms":1800000,
        "source_metadata":{"symbol":"BTCUSDT"},
    }
    manifest.update(manifest_overrides or {})
    (tmp_path / "btc_15m_6mo.manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_loads_complete_hash_verified_dataset(tmp_path):
    write_dataset(tmp_path)
    candles = load_binance_15m_dataset(tmp_path, "BTC")
    assert len(candles) == 2
    assert candles[0].symbol == "BTCUSDT"
    assert candles[1].close.as_tuple().digits == (1,0,1)


def test_rejects_hash_mismatch(tmp_path):
    write_dataset(tmp_path)
    with (tmp_path / "btc_15m_6mo.jsonl").open("a") as handle:
        handle.write("{}\n")
    with pytest.raises(ValueError, match="SHA-256"):
        load_binance_15m_dataset(tmp_path, "BTC")


def test_rejects_incomplete_manifest(tmp_path):
    write_dataset(tmp_path, manifest_overrides={"coverage_ppm":999999})
    with pytest.raises(ValueError, match="complete coverage"):
        load_binance_15m_dataset(tmp_path, "BTC")


def test_rejects_gapped_rows_even_when_manifest_claims_complete(tmp_path):
    rows = [
        {"asset":"BTC","symbol":"BTCUSDT","interval":"15m","open_time_ms":900000,
         "open":"100","high":"101","low":"99","close":"100","volume":"5"},
        {"asset":"BTC","symbol":"BTCUSDT","interval":"15m","open_time_ms":2700000,
         "open":"100","high":"102","low":"99","close":"101","volume":"6"},
    ]
    write_dataset(tmp_path, rows=rows)
    with pytest.raises(ValueError, match="gaps"):
        load_binance_15m_dataset(tmp_path, "BTC")
