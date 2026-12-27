import hashlib
import json
from decimal import Decimal

import pytest

from samer.market.toobit_trade_archive import write_trade_archive
from samer.neuromorphic.trade_flow import TradePrint


def test_archive_writes_atomic_jsonl_and_manifest_with_sha256(tmp_path):
    rows = [
        ("BTC-SWAP-USDT", TradePrint(100, Decimal("10.5"), Decimal("2"), True, "opaque-1")),
        ("ETH-SWAP-USDT", TradePrint(110, Decimal("20"), Decimal("1.5"), False, "opaque-2")),
    ]
    manifest = write_trade_archive(
        rows,
        tmp_path,
        capture_started_at="2026-12-27T00:00:00+00:00",
        capture_finished_at="2026-12-27T00:05:00+00:00",
    )
    data = (tmp_path / "trades.jsonl").read_bytes()
    parsed = [json.loads(line) for line in data.decode().splitlines()]
    assert manifest["trade_count"] == 2
    assert manifest["trade_side_signal_eligible"] is False
    assert "provisional" in manifest["buyer_is_maker_semantics"]
    assert manifest["per_symbol_count"] == {"BTC-SWAP-USDT": 1, "ETH-SWAP-USDT": 1}
    assert manifest["trades_jsonl_sha256"] == hashlib.sha256(data).hexdigest()
    assert parsed[0]["buyer_is_maker"] is True
    assert parsed[0]["inferred_taker_side"] == "sell"
    assert parsed[0]["exchange_reference_v_opaque"] == "opaque-1"
    assert (tmp_path / "manifest.json").exists()


def test_archive_refuses_to_overwrite_committed_dataset(tmp_path):
    rows = [("BTC-SWAP-USDT", TradePrint(100, Decimal("10"), Decimal("1"), True))]
    kwargs = {
        "capture_started_at": "start",
        "capture_finished_at": "finish",
    }
    write_trade_archive(rows, tmp_path, **kwargs)
    with pytest.raises(FileExistsError):
        write_trade_archive(rows, tmp_path, **kwargs)


def test_archive_rejects_invalid_maker_flag(tmp_path):
    rows = [("BTC-SWAP-USDT", TradePrint(100, Decimal("10"), Decimal("1"), "true"))]
    with pytest.raises(ValueError, match="buyer_is_maker"):
        write_trade_archive(
            rows, tmp_path,
            capture_started_at="start",
            capture_finished_at="finish",
        )
