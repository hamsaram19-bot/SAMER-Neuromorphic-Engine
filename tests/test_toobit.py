from decimal import Decimal
from samer.exchange.toobit import sign_query, validate_contract_quantity

def test_signature_is_lowercase_hmac_hex():
    signature = sign_query("secret", [("timestamp", "123"), ("recvWindow", "5000")])
    assert len(signature) == 64
    assert signature == signature.lower()

def test_contract_quantity_uses_multiplier_and_precision():
    contract = {
        "contractMultiplier": "0.01",
        "minTradePrecision": "0.1",
        "filters": [{"filterType": "LOT_SIZE", "minQty": "0.001", "stepSize": "0.001"}],
    }
    assert validate_contract_quantity(contract, Decimal("0.1"))
    assert not validate_contract_quantity(contract, Decimal("0.05"))
    assert not validate_contract_quantity(contract, Decimal("0"))

def test_contract_quantity_rejects_missing_metadata():
    assert not validate_contract_quantity({}, "1")
