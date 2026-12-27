"""Bounded reconnect orchestration for exchange feeds.

The factory must establish a new transport and complete any topic-specific
snapshot/resynchronization before returning an iterator. This helper does not
assume that replaying a WebSocket subscription restores an order book.
"""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import TypeVar

T = TypeVar("T")
StreamFactory = Callable[[], Awaitable[AsyncIterator[T]]]


@dataclass(frozen=True)
class ReconnectPolicy:
    max_retries: int = 5
    initial_delay_s: float = 0.5
    max_delay_s: float = 8.0
    multiplier: float = 2.0

    def __post_init__(self) -> None:
        if self.max_retries < 0:
            raise ValueError("max_retries cannot be negative")
        if self.initial_delay_s < 0 or self.max_delay_s < 0:
            raise ValueError("Reconnect delays cannot be negative")
        if self.multiplier < 1:
            raise ValueError("multiplier must be at least 1")


async def reconnecting_stream(
    factory: StreamFactory[T],
    policy: ReconnectPolicy | None = None,
) -> AsyncIterator[T]:
    """Yield from synchronized streams, retrying failures with bounded backoff.

    A normally-ended stream is treated as a disconnect. Cancellation always
    propagates immediately. Once retries are exhausted, the last failure is
    propagated; this function never silently returns stale data.
    """
    settings = policy or ReconnectPolicy()
    retries = 0
    delay = settings.initial_delay_s

    while True:
        try:
            stream = await factory()
            try:
                async for item in stream:
                    yield item
            finally:
                # Closing the outer generator must close the active transport
                # iterator so its cleanup hooks invalidate cached market data.
                close_stream = getattr(stream, "aclose", None)
                if close_stream is not None:
                    await close_stream()
            raise ConnectionError("Market stream ended unexpectedly")
        except asyncio.CancelledError:
            raise
        except Exception:
            if retries >= settings.max_retries:
                raise
            await asyncio.sleep(delay)
            retries += 1
            delay = min(settings.max_delay_s, delay * settings.multiplier)
