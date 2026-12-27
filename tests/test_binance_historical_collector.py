import json
import pytest

from samer.market.binance_historical_collector import collect_binance_and_archive


def row(ts):
    return [ts, "100", "102", "99", "101", "5", ts+899999, "505", 12, "2", "202", "0"]


class FakeBinance:
    def __init__(self, pages):
        self.pages = list(pages)
        self.calls = []
    def klines(self, symbol, interval, *, start_time, end_time, limit=1500):
        self.calls.append((symbol, interval, start_time, end_time, limit))
        return self.pages.pop(0) if self.pages else []


def test_forward_pagination_archives_independent_binance_provenance(tmp_path):
    source = FakeBinance([[row(0), row(900000)], [row(1800000)]])
    manifest = collect_binance_and_archive(
        source, asset="BTC", symbol="BTCUSDT", contract_type="PERPETUAL",
        interval="15m", start_time_ms=0, end_time_ms=1800000,
        destination=tmp_path/"btc", retrieved_at_ms=123, page_limit=2,
    )
    assert manifest["candle_count"] == 3
    assert manifest["missing_candle_count"] == 0
    assert manifest["source"] == "binance_usdm_futures_public_klines"
    assert manifest["source_metadata"]["venue"] == "BINANCE"
    assert manifest["source_metadata"]["market"] == "USDⓈ-M Futures"
    assert manifest["source_metadata"]["contract_type"] == "PERPETUAL"
    data = [json.loads(x) for x in (tmp_path/"btc.jsonl").read_text().splitlines()]
    assert all(x["symbol"] == "BTCUSDT" for x in data)


def test_forward_pagination_rejects_duplicate_and_nonprogressing_pages(tmp_path):
    source = FakeBinance([[row(0), row(900000)], [row(900000)]])
    with pytest.raises(ValueError):
        collect_binance_and_archive(
            source, asset="BTC", symbol="BTCUSDT", contract_type="PERPETUAL",
            interval="15m", start_time_ms=0, end_time_ms=1800000,
            destination=tmp_path/"dup", retrieved_at_ms=1, page_limit=2,
        )


def test_partial_history_is_reported_not_filled(tmp_path):
    source = FakeBinance([[row(0), row(1800000)]])
    manifest = collect_binance_and_archive(
        source, asset="BTC", symbol="BTCUSDT", contract_type="PERPETUAL",
        interval="15m", start_time_ms=0, end_time_ms=1800000,
        destination=tmp_path/"gap", retrieved_at_ms=1,
    )
    assert manifest["gaps"] == [[900000, 900000]]
    assert manifest["missing_candle_count"] == 1
    assert manifest["coverage_ppm"] == 666666
