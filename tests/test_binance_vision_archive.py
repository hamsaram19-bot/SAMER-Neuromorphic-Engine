from datetime import date

import pytest

from samer.market.binance_vision_archive import (
    BinanceVisionError, _parse_checksum, collect_daily_archives,
)


def test_parse_sha256_checksum_variants():
    digest = "a" * 64
    assert _parse_checksum((digest + "  file.zip").encode()) == digest
    assert _parse_checksum((digest + " *file.zip").encode()) == digest


def test_rejects_missing_checksum_digest():
    with pytest.raises(BinanceVisionError):
        _parse_checksum(b"not-a-checksum")


def test_date_range_validation():
    with pytest.raises(ValueError):
        collect_daily_archives("BTC", date(2026,7,2), date(2026,7,1))
    with pytest.raises(ValueError):
        collect_daily_archives("DOGE", date(2026,7,1), date(2026,7,1))
    with pytest.raises(ValueError):
        collect_daily_archives("BTC", date(2026,7,1), date(2026,7,1), workers=0)
