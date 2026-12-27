"""Downloader/parser for official Binance Vision USD-M daily kline archives."""
from __future__ import annotations

import csv
import hashlib
import io
import re
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

BASE_URL = "https://data.binance.vision/data/futures/um/daily/klines"
SYMBOLS = {"BTC":"BTCUSDT","ETH":"ETHUSDT","SOL":"SOLUSDT","TRX":"TRXUSDT","XAU":"XAUUSDT"}
INTERVAL = "15m"
_HEX = re.compile(r"^[0-9a-fA-F]{64}$")


class BinanceVisionError(RuntimeError):
    pass


def _download(url: str, *, timeout: float = 25.0, attempts: int = 4) -> bytes | None:
    for attempt in range(attempts):
        request = Request(url, headers={"User-Agent":"SAMER-Neuromorphic-Engine/0.1 research archive"}, method="GET")
        try:
            with urlopen(request, timeout=timeout) as response:
                return response.read()
        except HTTPError as exc:
            if exc.code == 404:
                return None
            if exc.code in (418, 429) or exc.code >= 500:
                if attempt + 1 < attempts:
                    retry = exc.headers.get("Retry-After")
                    try:
                        delay = min(8.0, max(0.5, float(retry))) if retry else 0.5 * (2 ** attempt)
                    except ValueError:
                        delay = 0.5 * (2 ** attempt)
                    time.sleep(delay)
                    continue
            raise BinanceVisionError(f"Binance Vision HTTP {exc.code}: {url}") from None
        except (URLError, TimeoutError):
            if attempt + 1 < attempts:
                time.sleep(0.5 * (2 ** attempt))
                continue
            raise BinanceVisionError(f"Binance Vision network failure: {url}") from None
    raise BinanceVisionError(f"Binance Vision retries exhausted: {url}")


def _parse_checksum(payload: bytes) -> str:
    text = payload.decode("utf-8", errors="strict").strip()
    candidates = text.replace("*", " ").split()
    digest = next((token for token in candidates if _HEX.fullmatch(token)), None)
    if not digest:
        raise BinanceVisionError("archive checksum file does not contain a SHA-256 digest")
    return digest.lower()


def fetch_daily_klines(asset: str, day: date) -> dict[str, object]:
    """Download one daily archive, verify its published checksum, and parse 12-column rows."""
    if asset not in SYMBOLS:
        raise ValueError("asset is not in the approved research universe")
    symbol = SYMBOLS[asset]
    filename = f"{symbol}-{INTERVAL}-{day:%Y-%m-%d}.zip"
    url = f"{BASE_URL}/{symbol}/{INTERVAL}/{filename}"
    archive = _download(url)
    if archive is None:
        return {"date": day.isoformat(), "status":"missing", "url":url, "rows":[]}
    checksum_payload = _download(url + ".CHECKSUM")
    if checksum_payload is None:
        raise BinanceVisionError(f"missing published checksum for {filename}")
    expected = _parse_checksum(checksum_payload)
    actual = hashlib.sha256(archive).hexdigest()
    if actual != expected:
        raise BinanceVisionError(f"SHA-256 mismatch for {filename}")

    rows: list[list[object]] = []
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
            csv_names = [name for name in zipped.namelist() if name.lower().endswith(".csv")]
            if len(csv_names) != 1:
                raise BinanceVisionError(f"expected exactly one CSV in {filename}")
            with zipped.open(csv_names[0]) as raw:
                reader = csv.reader(io.TextIOWrapper(raw, encoding="utf-8", newline=""))
                for line_number, fields in enumerate(reader, start=1):
                    if not fields:
                        continue
                    if line_number == 1 and not fields[0].strip().isdigit():
                        continue  # Some archive vintages include a header row.
                    if len(fields) != 12:
                        raise BinanceVisionError(f"invalid CSV column count in {filename}:{line_number}")
                    try:
                        row: list[object] = [
                            int(fields[0]), fields[1], fields[2], fields[3], fields[4],
                            fields[5], int(fields[6]), fields[7], int(fields[8]),
                            fields[9], fields[10], fields[11],
                        ]
                    except (ValueError, IndexError):
                        raise BinanceVisionError(f"invalid numeric field in {filename}:{line_number}") from None
                    rows.append(row)
    except zipfile.BadZipFile:
        raise BinanceVisionError(f"invalid ZIP archive: {filename}") from None

    return {
        "date": day.isoformat(), "status":"available", "url":url,
        "archive_sha256":actual, "rows":rows,
    }


def collect_daily_archives(asset: str, start_day: date, end_day: date, *, workers: int = 4) -> dict[str, object]:
    if asset not in SYMBOLS:
        raise ValueError("asset is not in the approved research universe")
    if start_day > end_day:
        raise ValueError("start_day must not exceed end_day")
    if not 1 <= workers <= 8:
        raise ValueError("workers must be between 1 and 8")
    days = []
    current = start_day
    while current <= end_day:
        days.append(current)
        current += timedelta(days=1)
    results: dict[str, dict[str, object]] = {}
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fetch_daily_klines, asset, day): day for day in days}
        for future in as_completed(futures):
            day = futures[future]
            try:
                results[day.isoformat()] = future.result()
            except (BinanceVisionError, ValueError, OSError) as exc:
                errors.append(f"{day.isoformat()}: {exc}")
    ordered = [results[d.isoformat()] for d in days if d.isoformat() in results]
    rows = [row for result in ordered for row in result.get("rows", [])]
    return {
        "symbol": SYMBOLS[asset],
        "rows": rows,
        "daily_files": [
            {key:value for key,value in result.items() if key != "rows"}
            for result in ordered
        ],
        "missing_days": [result["date"] for result in ordered if result["status"] == "missing"],
        "errors": errors,
    }
