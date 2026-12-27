import asyncio

import pytest

from samer.exchange.reconnect import ReconnectPolicy, reconnecting_stream


def async_items(values):
    async def iterator():
        for value in values:
            yield value
    return iterator()


def test_reconnects_after_stream_ends():
    async def scenario():
        calls = 0

        async def factory():
            nonlocal calls
            calls += 1
            if calls == 1:
                return async_items([1])
            return async_items([2, 3])

        result = []
        async for item in reconnecting_stream(
            factory, ReconnectPolicy(max_retries=2, initial_delay_s=0, max_delay_s=0)
        ):
            result.append(item)
            if len(result) == 3:
                break
        assert result == [1, 2, 3]
        assert calls == 2

    asyncio.run(scenario())


def test_retry_limit_propagates_last_error():
    async def scenario():
        calls = 0

        async def factory():
            nonlocal calls
            calls += 1
            raise OSError("offline")

        with pytest.raises(OSError, match="offline"):
            async for _ in reconnecting_stream(
                factory, ReconnectPolicy(max_retries=2, initial_delay_s=0, max_delay_s=0)
            ):
                pass
        assert calls == 3

    asyncio.run(scenario())


def test_cancellation_is_not_retried():
    async def scenario():
        calls = 0

        async def factory():
            nonlocal calls
            calls += 1
            raise asyncio.CancelledError()

        with pytest.raises(asyncio.CancelledError):
            async for _ in reconnecting_stream(factory):
                pass
        assert calls == 1

    asyncio.run(scenario())


def test_reconnect_policy_rejects_invalid_values():
    with pytest.raises(ValueError):
        ReconnectPolicy(max_retries=-1)
    with pytest.raises(ValueError):
        ReconnectPolicy(multiplier=0.5)
