"""Bounded, paginated Toobit public-kline collection and archival."""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

from samer.market.dataset_archive import archive_report
from samer.market.historical_data import INTERVAL_MS, DataQualityReport, validate_klines


class KlineSource(Protocol):
    def klines(self, asset: str, interval: str, *, start_time: int | None = None,
               end_time: int | None = None, limit: int = 1000): ...


def collect_and_archive(
    client: KlineSource, *, asset: str, interval: str,
    start_time_ms: int, end_time_ms: int,
    destination: str | Path, retrieved_at_ms: int,
    page_limit: int = 1000,
) -> dict[str, object]:
    """Collect a bounded inclusive time range; gaps remain explicit in archive."""
    if interval not in INTERVAL_MS:
        raise ValueError("unsupported fixed-duration interval")
    if start_time_ms < 0 or end_time_ms < start_time_ms:
        raise ValueError("invalid historical time range")
    if not 1 <= page_limit <= 1000:
        raise ValueError("page_limit must be between 1 and 1000")

    rows: list[list[object]] = []
    cursor = start_time_ms
    step = INTERVAL_MS[interval]
    symbol: str | None = None
    while cursor <= end_time_ms:
        page = client.klines(asset, interval, start_time=cursor,
                             end_time=end_time_ms, limit=page_limit)
        if not page:
            break
        if not isinstance(page, list):
            raise ValueError("kline source returned a non-list page")
        page_times = []
        for row in page:
            if not isinstance(row, (list, tuple)) or not row:
                raise ValueError("malformed kline page")
            timestamp = int(row[0])
            if timestamp < cursor:
                continue
            if timestamp > end_time_ms:
                continue
            if page_times and timestamp <= page_times[-1]:
                raise ValueError("source page is not strictly chronological")
            page_times.append(timestamp)
            rows.append(list(row))
        if not page_times:
            break
        next_cursor = page_times[-1] + step
        if next_cursor <= cursor:
            raise ValueError("kline pagination made no forward progress")
        cursor = next_cursor
        if len(page) < page_limit:
            break

    if not rows:
        raise ValueError("no candles returned for requested historical range")
    # The exact symbol is resolved by the client's metadata-gated klines call;
    # require the caller/source to expose the mapping rather than invent aliases.
    contracts = client.eligible_contracts() if hasattr(client, "eligible_contracts") else {}
    contract = contracts.get(asset, {}) if isinstance(contracts, dict) else {}
    symbol = contract.get("symbol")
    if not symbol:
        raise ValueError("could not resolve verified exchange symbol for archive")
    report = validate_klines(rows, asset=asset, symbol=symbol, interval=interval)
    manifest = archive_report(report, destination, source="toobit_public_usdtm_klines",
                              retrieved_at_ms=retrieved_at_ms)
    manifest["requested_start_time_ms"] = start_time_ms
    manifest["requested_end_time_ms"] = end_time_ms
    return manifest
