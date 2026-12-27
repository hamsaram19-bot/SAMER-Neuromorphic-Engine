"""Bounded, paginated Toobit public-kline collection and archival."""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

from samer.market.dataset_archive import archive_report
from samer.market.historical_data import INTERVAL_MS, validate_klines


class KlineSource(Protocol):
    def klines(self, asset: str, interval: str, *, start_time: int | None = None,
               end_time: int | None = None, limit: int = 1000): ...


def collect_and_archive(
    client: KlineSource, *, asset: str, interval: str,
    start_time_ms: int, end_time_ms: int,
    destination: str | Path, retrieved_at_ms: int,
    page_limit: int = 1000,
) -> dict[str, object]:
    """Collect a bounded range by paging backward from endTime.

    Toobit may return the newest limit candles even when startTime is far
    behind the requested end. Backward endTime pagination avoids silently
    treating that newest page as a complete historical range.
    """
    if interval not in INTERVAL_MS:
        raise ValueError("unsupported fixed-duration interval")
    if start_time_ms < 0 or end_time_ms < start_time_ms:
        raise ValueError("invalid historical time range")
    if not 1 <= page_limit <= 1000:
        raise ValueError("page_limit must be between 1 and 1000")
    step = INTERVAL_MS[interval]
    if start_time_ms % step or end_time_ms % step:
        raise ValueError("historical time range must align to the candle interval")

    rows_by_time: dict[int, list[object]] = {}
    cursor_end = end_time_ms
    while cursor_end >= start_time_ms:
        page = client.klines(
            asset, interval, start_time=start_time_ms,
            end_time=cursor_end, limit=page_limit,
        )
        if not page:
            break
        if not isinstance(page, list):
            raise ValueError("kline source returned a non-list page")
        page_times: list[int] = []
        page_rows: list[list[object]] = []
        for row in page:
            if not isinstance(row, (list, tuple)) or not row:
                raise ValueError("malformed kline page")
            timestamp = int(row[0])
            if timestamp < start_time_ms or timestamp > cursor_end:
                continue
            if page_times and timestamp <= page_times[-1]:
                raise ValueError("source page is not strictly chronological")
            page_times.append(timestamp)
            page_rows.append(list(row))
        if not page_times:
            raise ValueError("kline pagination returned no candles within the requested cursor")
        for timestamp, row in zip(page_times, page_rows):
            if timestamp in rows_by_time:
                raise ValueError("duplicate candle returned across pagination pages")
            rows_by_time[timestamp] = row

        oldest_time = page_times[0]
        if oldest_time <= start_time_ms or len(page) < page_limit:
            break
        next_end = oldest_time - step
        if next_end >= cursor_end:
            raise ValueError("kline pagination made no backward progress")
        cursor_end = next_end

    if not rows_by_time:
        raise ValueError("no candles returned for requested historical range")

    contracts = client.eligible_contracts() if hasattr(client, "eligible_contracts") else {}
    contract = contracts.get(asset, {}) if isinstance(contracts, dict) else {}
    symbol = contract.get("symbol")
    if not symbol:
        raise ValueError("could not resolve verified exchange symbol for archive")
    rows = [rows_by_time[timestamp] for timestamp in sorted(rows_by_time)]
    report = validate_klines(rows, asset=asset, symbol=symbol, interval=interval)
    return archive_report(
        report, destination, source="toobit_public_usdtm_klines",
        retrieved_at_ms=retrieved_at_ms,
        requested_start_time_ms=start_time_ms,
        requested_end_time_ms=end_time_ms,
    )
