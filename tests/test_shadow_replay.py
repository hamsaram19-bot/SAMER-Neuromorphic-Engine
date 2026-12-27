from decimal import Decimal

import pytest

from samer.exchange.order_book import OrderBookSnapshot
from samer.neuromorphic.replay import ReplayConfig, replay_shadow


def snap(ts, bid, ask, bid_qty="8", ask_qty="2"):
    return OrderBookSnapshot(
        symbol="BTC-SWAP-USDT", timestamp_ms=ts, version=None,
        bids=((Decimal(bid), Decimal(bid_qty)),),
        asks=((Decimal(ask), Decimal(ask_qty)),),
    )


def series():
    return (
        snap(1_000, "100", "100.1"),
        snap(2_000, "100.2", "100.3"),
        snap(3_000, "100.4", "100.5"),
        snap(4_000, "100.1", "100.2", "2", "8"),
    )


def test_replay_is_deterministic():
    a = replay_shadow(series())
    b = replay_shadow(series())
    assert a == b
    assert len(a) == 4


def test_prefix_replay_is_identical_to_same_prefix_of_full_replay():
    events = series()
    prefix = replay_shadow(events[:3])
    full = replay_shadow(events)
    assert prefix == full[:3]


def test_replay_uses_only_prior_observations_for_returns():
    events = series()
    first_three = replay_shadow(events[:3])
    all_four = replay_shadow(events)
    assert first_three[2] == all_four[2]
    assert first_three[2].features.return_bps == all_four[2].features.return_bps


def test_replay_rejects_non_monotonic_or_mixed_symbol_streams():
    with pytest.raises(ValueError):
        replay_shadow((snap(1000, "100", "101"), snap(1000, "101", "102")))
    other = OrderBookSnapshot(
        symbol="ETH-SWAP-USDT", timestamp_ms=2000, version=None,
        bids=((Decimal("100"), Decimal("1")),),
        asks=((Decimal("101"), Decimal("1")),),
    )
    with pytest.raises(ValueError):
        replay_shadow((snap(1000, "100", "101"), other))


def test_replay_has_no_execution_phase_and_first_event_is_observe():
    results = replay_shadow(series())
    assert results[0].gate.phase == "OBSERVE"
    assert all(item.gate.phase in {"OBSERVE", "CANDIDATE"} for item in results)
    assert all(not item.gate.phase.startswith("LIVE") for item in results)


def test_replay_config_validation():
    with pytest.raises(ValueError):
        replay_shadow(series(), config=ReplayConfig(history_size=0))
    with pytest.raises(ValueError):
        replay_shadow(series(), config=ReplayConfig(candidate_threshold=Decimal("2")))
