"""Forward-paginated Binance USDⓈ-M historical OHLCV collection."""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

from samer.market.dataset_archive import archive_report
from samer.market.historical_data import INTERVAL_MS, validate_klines


class BinanceKlineSource(Protocol):
    def klines(self, symbol: str, interval: str, *, start_time: int,
               end_time: int, limit: int = 1500): ...


def collect_binance_and_archive(
    client: BinanceKlineSource, *, asset: str, symbol: str, contract_type: str,
    interval: str, start_time_ms: int, end_time_ms: int,
    destination: str | Path, retrieved_at_ms: int, page_limit: int = 1500,
) -> dict[str, object]:
    """Collect chronological pages; never silently fill gaps or mix venues."""
    if interval not in INTERVAL_MS:
        raise ValueError("unsupported fixed-duration interval")
    if start_time_ms < 0 or end_time_ms < start_time_ms:
        raise ValueError("invalid historical time range")
    if not 1 <= page_limit <= 1500:
        raise ValueError("page_limit must be between 1 and 1500")
    step = INTERVAL_MS[interval]
    if start_time_ms % step or end_time_ms % step:
        raise ValueError("historical time range must align to candle interval")

    rows_by_time: dict[int, list[object]] = {}
    cursor = start_time_ms
    while cursor <= end_time_ms:
        page = client.klines(
            symbol, interval, start_time=cursor,
            end_time=end_time_ms, limit=page_limit,
        )
        if not page:
            break
        page_times: list[int] = []
        for row in page:
            if not isinstance(row, (list, tuple)) or len(row) != 12:
                raise ValueError("malformed Binance kline row")
            timestamp = int(row[0])
            if timestamp < cursor:
                raise ValueError("Binance page returned data before pagination cursor")
            if timestamp > end_time_ms:
                continue
            if page_times and timestamp <= page_times[-1]:
                raise ValueError("Binance page is not strictly chronological")
            page_times.append(timestamp)
            if timestamp in rows_by_time:
                raise ValueError("duplicate candle returned across Binance pages")
            rows_by_time[timestamp] = list(row)
        if not page_times:
            raise ValueError("Binance pagination made no progress within requested range")
        next_cursor = page_times[-1] + step
        if next_cursor <= cursor:
            raise ValueError("Binance pagination cursor did not advance")
        cursor = next_cursor

    if not rows_by_time:
        raise ValueError("Binance returned no candles for requested range")
    report = validate_klines(
        [rows_by_time[t] for t in sorted(rows_by_time)],
        asset=asset, symbol=symbol, interval=interval,
    )
    return archive_report(
        report, destination, source="binance_usdm_futures_public_klines",
        retrieved_at_ms=retrieved_at_ms,
        requested_start_time_ms=start_time_ms,
        requested_end_time_ms=end_time_ms,
        source_metadata={
            "venue": "BINANCE",
            "market": "USDⓈ-M Futures",
            "contract_type": contract_type,
            "quote_asset": "USDT",
            "interval": interval,
        },
    )
