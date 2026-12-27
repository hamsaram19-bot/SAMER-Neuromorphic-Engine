"""Strict, Decimal-based validation for Toobit historical OHLCV candles."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Iterable, Sequence

from samer.config import ALLOWED_ASSETS

INTERVAL_MS = {
    "1m": 60_000, "5m": 300_000, "15m": 900_000,
    "30m": 1_800_000, "1h": 3_600_000, "2h": 7_200_000,
    "4h": 14_400_000, "6h": 21_600_000, "12h": 43_200_000,
    "1d": 86_400_000, "1w": 604_800_000,
}


@dataclass(frozen=True)
class HistoricalCandle:
    asset: str
    symbol: str
    interval: str
    open_time_ms: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    quote_volume: Decimal | None = None
    trades: int | None = None


@dataclass(frozen=True)
class DataQualityReport:
    asset: str
    symbol: str
    interval: str
    candles: tuple[HistoricalCandle, ...]
    gaps: tuple[tuple[int, int], ...]
    first_open_time_ms: int
    last_open_time_ms: int


def _decimal(value: object, field: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f"invalid {field}") from None
    if not result.is_finite():
        raise ValueError(f"non-finite {field}")
    return result


def validate_klines(
    rows: Iterable[Sequence[object]], *, asset: str, symbol: str, interval: str,
) -> DataQualityReport:
    """Parse and validate chronological Toobit /quote/v1/klines rows.

    Invalid rows, duplicate/out-of-order timestamps and malformed OHLCV are
    rejected. Missing intervals are reported as gaps, never silently filled.
    """
    if asset not in ALLOWED_ASSETS:
        raise ValueError("asset is not allowlisted")
    if not symbol or not isinstance(symbol, str):
        raise ValueError("verified exchange symbol is required")
    if interval not in INTERVAL_MS:
        raise ValueError("interval has no fixed duration for gap validation")

    candles: list[HistoricalCandle] = []
    step = INTERVAL_MS[interval]
    previous_time: int | None = None
    gaps: list[tuple[int, int]] = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 6:
            raise ValueError("each kline row must contain at least six fields")
        try:
            timestamp = int(row[0])
        except (ValueError, TypeError, OverflowError):
            raise ValueError("invalid candle open timestamp") from None
        if timestamp < 0 or timestamp % step != 0:
            raise ValueError("candle timestamp is negative or not interval-aligned")
        if previous_time is not None:
            if timestamp <= previous_time:
                raise ValueError("kline timestamps must be strictly increasing and unique")
            if timestamp - previous_time > step:
                gaps.append((previous_time + step, timestamp - step))

        op = _decimal(row[1], "open")
        high = _decimal(row[2], "high")
        low = _decimal(row[3], "low")
        close = _decimal(row[4], "close")
        volume = _decimal(row[5], "volume")
        quote_volume = _decimal(row[7], "quote volume") if len(row) > 7 and row[7] not in (None, "") else None
        trades = int(row[8]) if len(row) > 8 and row[8] not in (None, "") else None
        if min(op, high, low, close) <= 0 or volume < 0:
            raise ValueError("OHLC prices must be positive and volume non-negative")
        if high < max(op, close, low) or low > min(op, close, high):
            raise ValueError("inconsistent OHLC bounds")
        if quote_volume is not None and quote_volume < 0:
            raise ValueError("quote volume must be non-negative")
        if trades is not None and trades < 0:
            raise ValueError("trade count must be non-negative")
        candles.append(HistoricalCandle(
            asset, symbol, interval, timestamp, op, high, low, close,
            volume, quote_volume, trades,
        ))
        previous_time = timestamp

    if not candles:
        raise ValueError("no historical candles received")
    return DataQualityReport(
        asset=asset, symbol=symbol, interval=interval, candles=tuple(candles),
        gaps=tuple(gaps), first_open_time_ms=candles[0].open_time_ms,
        last_open_time_ms=candles[-1].open_time_ms,
    )
