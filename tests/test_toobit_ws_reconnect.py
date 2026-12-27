import asyncio

import pytest

import samer.exchange.toobit_ws as ws_module
from samer.exchange.market_health import MarketDataHealth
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
            ["BTCUSDT"],
            timestamp_extractor=lambda message: 1,
            health=health,
            reconnect_policy=ReconnectPolicy(
                max_retries=2, initial_delay_s=0, max_delay_s=0
            ),
        ):
            result.append(message["n"])
            if len(result) == 3:
                break

        assert result == [1, 2, 3]
        assert calls == 2

    asyncio.run(scenario())


def test_depth_reconnect_refused_without_snapshot_resync():
    async def scenario():
        stream = ws_module.stream_market_reconnecting(
            ["BTCUSDT"],
            timestamp_extractor=lambda message: 1,
            topic="depth",
        )
        with pytest.raises(ValueError, match="snapshot resync"):
            await anext(stream)

    asyncio.run(scenario())
