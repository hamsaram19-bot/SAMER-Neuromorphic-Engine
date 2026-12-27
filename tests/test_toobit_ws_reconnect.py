import asyncio
import time
from decimal import Decimal

import pytest

import samer.exchange.toobit_ws as ws_module
from samer.exchange.market_health import MarketDataHealth
from samer.exchange.order_book import parse_depth_snapshot
from samer.exchange.reconnect import ReconnectPolicy


def items(values):
    async def iterator():
        for value in values:
            yield value
    return iterator()


def test_reconnecting_market_stream_retries_and_resets_health(monkeypatch):
    async def scenario():
        calls = 0
        health = MarketDataHealth()
        def fake_checked_stream(**kwargs):
            nonlocal calls
            calls += 1
            return items([{"n": 1}] if calls == 1 else [{"n": 2}, {"n": 3}])
        monkeypatch.setattr(ws_module, "stream_market_checked", fake_checked_stream)
        result = []
        async for message in ws_module.stream_market_reconnecting(
            ["BTCUSDT"], timestamp_extractor=lambda message: 1, health=health,
            reconnect_policy=ReconnectPolicy(max_retries=2, initial_delay_s=0, max_delay_s=0),
        ):
            result.append(message["n"])
            if len(result) == 3:
                break
        assert result == [1, 2, 3]
        assert calls == 2
    asyncio.run(scenario())


def sample_snapshot():
    return {"topic": "depth", "f": True, "data": [{
        "s": "BTC-SWAP-USDT", "t": int(time.time() * 1000), "v": "12345_18",
        "b": [["100", "2"], ["99", "3"]],
        "a": [["101", "4"], ["102", "5"]],
    }]}


def test_parse_depth_snapshot_uses_decimal_and_full_book_levels():
    snapshot = parse_depth_snapshot(sample_snapshot())
    assert snapshot.symbol == "BTC-SWAP-USDT"
    assert snapshot.version == "12345_18"
    assert snapshot.bids[0] == (Decimal("100"), Decimal("2"))
    assert snapshot.asks[0] == (Decimal("101"), Decimal("4"))


@pytest.mark.parametrize("mutate", [
    lambda m: m["data"][0].update(b=[["101", "1"]]),
    lambda m: m["data"][0].update(a=[["99", "1"]]),
    lambda m: m["data"][0].update(b=[["100", "0"]]),
])
def test_parse_depth_snapshot_rejects_untrusted_book(mutate):
    message = sample_snapshot()
    mutate(message)
    with pytest.raises(ValueError):
        parse_depth_snapshot(message)


def test_depth_reconnect_requires_fresh_initial_snapshot_and_no_fake_sequence(monkeypatch):
    async def scenario():
        health = MarketDataHealth()
        monkeypatch.setattr(ws_module, "stream_market", lambda symbols, topic: items([sample_snapshot()]))
        stream = ws_module.stream_market_reconnecting(
            ["BTC-SWAP-USDT"], timestamp_extractor=lambda m: m["data"][0]["t"],
            topic="depth", health=health,
            reconnect_policy=ReconnectPolicy(max_retries=0, initial_delay_s=0, max_delay_s=0),
        )
        result = await anext(stream)
        assert parse_depth_snapshot(result).symbol == "BTC-SWAP-USDT"
    asyncio.run(scenario())


def test_depth_reconnect_rejects_non_unique_version_as_sequence():
    async def scenario():
        stream = ws_module.stream_market_reconnecting(
            ["BTC-SWAP-USDT"], timestamp_extractor=lambda m: 1,
            topic="depth", sequence_extractor=lambda m: 1,
        )
        with pytest.raises(ValueError, match="not guaranteed unique"):
            await anext(stream)
    asyncio.run(scenario())


def test_depth_stream_rejects_non_initial_frame_after_connect(monkeypatch):
    async def scenario():
        frame = sample_snapshot()
        frame["f"] = False
        monkeypatch.setattr(ws_module, "stream_market", lambda symbols, topic: items([frame]))
        stream = ws_module.stream_market_checked(
            ["BTC-SWAP-USDT"], timestamp_extractor=lambda m: m["data"][0]["t"], topic="depth"
        )
        with pytest.raises(ws_module.MarketFeedUnhealthy, match="missing_initial_depth_snapshot"):
            await anext(stream)
    asyncio.run(scenario())


def test_subsequent_depth_frames_are_replacement_snapshots():
    second = sample_snapshot()
    second["f"] = False
    second["data"][0]["b"] = [["100", "1"]]
    parsed = parse_depth_snapshot(second)
    assert parsed.bids == ((Decimal("100"), Decimal("1")),)
