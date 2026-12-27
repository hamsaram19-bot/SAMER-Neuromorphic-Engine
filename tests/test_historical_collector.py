import pytest

from samer.market.historical_collector import collect_and_archive


class FakeSource:
    def __init__(self, pages):
        self.pages = list(pages)
        self.calls = []
    def klines(self, asset, interval, *, start_time=None, end_time=None, limit=1000):
        self.calls.append((asset, interval, start_time, end_time, limit))
        return self.pages.pop(0) if self.pages else []
    def eligible_contracts(self):
        return {"BTC": {"symbol": "BTC-SWAP-USDT"}}


def row(ts):
    return [ts, "100", "102", "99", "101", "5", 0, "505", 12]


def test_collects_pages_and_archives_exact_contract_symbol(tmp_path):
    source = FakeSource([[row(60_000), row(120_000)], [row(0)]])
    manifest = collect_and_archive(
        source, asset="BTC", interval="1m", start_time_ms=0,
        end_time_ms=120_000, destination=tmp_path / "btc", retrieved_at_ms=999,
        page_limit=2,
    )
    assert manifest["candle_count"] == 3
    assert manifest["symbol"] == "BTC-SWAP-USDT"
    import json
    persisted = json.loads((tmp_path / "btc.manifest.json").read_text())
    assert persisted["requested_start_time_ms"] == 0
    assert persisted["requested_end_time_ms"] == 120_000
    assert len(source.calls) == 2
    assert source.calls[1][3] == 0


def test_empty_range_and_invalid_pagination_fail_closed(tmp_path):
    with pytest.raises(ValueError):
        collect_and_archive(FakeSource([[]]), asset="BTC", interval="1m",
            start_time_ms=0, end_time_ms=60_000, destination=tmp_path / "empty", retrieved_at_ms=1)
    with pytest.raises(ValueError):
        collect_and_archive(FakeSource([]), asset="BTC", interval="1m",
            start_time_ms=0, end_time_ms=60_000, destination=tmp_path / "bad", retrieved_at_ms=1,
            page_limit=0)


def test_rejects_source_page_that_does_not_progress(tmp_path):
    source = FakeSource([[row(0), row(0)]])
    with pytest.raises(ValueError):
        collect_and_archive(source, asset="BTC", interval="1m", start_time_ms=0,
            end_time_ms=60_000, destination=tmp_path / "dup", retrieved_at_ms=1, page_limit=2)


def test_pagination_rejects_repeated_page_when_end_time_is_ignored(tmp_path):
    source = FakeSource([[row(60_000), row(120_000)], [row(60_000), row(120_000)]])
    with pytest.raises(ValueError):
        collect_and_archive(
            source, asset="BTC", interval="1m", start_time_ms=0,
            end_time_ms=120_000, destination=tmp_path / "repeat",
            retrieved_at_ms=1, page_limit=2,
        )


def test_short_page_does_not_stop_while_earlier_range_remains(tmp_path):
    source = FakeSource([[row(120_000), row(180_000)], [row(0), row(60_000)]])
    manifest = collect_and_archive(
        source, asset="BTC", interval="1m", start_time_ms=0,
        end_time_ms=180_000, destination=tmp_path / "short-page",
        retrieved_at_ms=1, page_limit=3,
    )
    assert manifest["candle_count"] == 4
    assert len(source.calls) == 2
