import hashlib
import json

import pytest

from scripts.run_historical_backtest import load_contract_rules


def write_snapshot(tmp_path, item):
    path = tmp_path / "contracts.json"
    payload = json.dumps({
        "source": "toobit_public_exchangeInfo",
        "retrieved_at_ms": 123,
        "contracts": {"BTC": item},
    }, sort_keys=True).encode()
    path.write_bytes(payload)
    (tmp_path / "contracts.json.sha256").write_text(hashlib.sha256(payload).hexdigest())
    return path


def valid_item():
    return {
        "symbol": "BTC-SWAP-USDT",
        "contract_multiplier": "0.001",
        "min_underlying_qty": "0.0001",
        "underlying_step_size": "0.0001",
        "contract_qty_precision": "0.1",
        "max_underlying_qty": "100",
        "min_notional_enforced_for_quantity_orders": "0",
        "inverse": False,
        "quote_asset": "USDT",
        "status": "TRADING",
    }


def test_loads_hash_verified_current_contract_rules(tmp_path):
    rules = load_contract_rules(write_snapshot(tmp_path, valid_item()), "BTC", "BTC-SWAP-USDT")
    assert str(rules.contract_multiplier) == "0.001"
    assert str(rules.underlying_step_size) == "0.0001"
    assert str(rules.max_underlying_qty) == "100"


def test_rejects_tampered_contract_snapshot(tmp_path):
    path = write_snapshot(tmp_path, valid_item())
    path.write_text("{}")
    with pytest.raises(ValueError, match="SHA-256"):
        load_contract_rules(path, "BTC", "BTC-SWAP-USDT")


def test_rejects_inverse_or_wrong_symbol_contract(tmp_path):
    item = valid_item()
    item["inverse"] = True
    with pytest.raises(ValueError, match="active linear"):
        load_contract_rules(write_snapshot(tmp_path, item), "BTC", "BTC-SWAP-USDT")
