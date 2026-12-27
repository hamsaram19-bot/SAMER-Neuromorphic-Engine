from decimal import Decimal

from scripts.evaluate_binance_walk_forward import encode


def test_encode_dataclass_decimals_and_tuples():
    from dataclasses import dataclass

    @dataclass(frozen=True)
    class Sample:
        value: Decimal
        labels: tuple[str, ...]

    assert encode(Sample(Decimal("1.25"), ("a", "b"))) == {"value":"1.25","labels":["a","b"]}
