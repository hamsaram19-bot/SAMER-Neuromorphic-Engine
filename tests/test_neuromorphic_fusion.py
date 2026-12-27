from dataclasses import replace
from decimal import Decimal

import pytest

from samer.exchange.order_book import OrderBookSnapshot
from samer.exchange.order_book_metrics import compute_order_book_metrics
from samer.market.features import extract_market_features
from samer.market.regime import classify_regime
from samer.neuromorphic.evidence import SpecialistEvidence, build_specialist_evidence
from samer.neuromorphic.fusion import fuse_evidence
from samer.neuromorphic.phase_gate import evaluate_shadow_gate


def sample_features():
    snapshot = OrderBookSnapshot(
        symbol="BTC-SWAP-USDT", timestamp_ms=10_000, version=None,
        bids=((Decimal("100"), Decimal("8")),),
        asks=((Decimal("100.1"), Decimal("2")),),
    )
    metrics = compute_order_book_metrics(snapshot, max_spread_bps="100")
    return extract_market_features(metrics, previous_mid="99.9",
                                    prior_returns_bps=(Decimal("1"), Decimal("2")))


def test_specialists_emit_bounded_independent_channels():
    features = sample_features()
    regime = classify_regime(features, high_volatility_bps="1000")
    evidence = build_specialist_evidence(features, regime)
    assert {item.channel for item in evidence} == {"trend", "liquidity", "volatility"}
    assert all(-1 <= item.value <= 1 and 0 <= item.confidence <= 1 for item in evidence)
    assert all(item.valid_until_ms == 15_000 for item in evidence)


def test_invalid_features_produce_zero_confidence_not_fake_neutral_certainty():
    features = replace(sample_features(), valid=False, reason_codes=("stale_feed",))
    evidence = build_specialist_evidence(features, classify_regime(features))
    assert all(item.confidence == 0 for item in evidence)


def test_fusion_rejects_expired_future_and_zero_confidence_evidence():
    good = SpecialistEvidence("trend", Decimal("0.8"), Decimal("0.9"), 100, 200, ())
    expired = SpecialistEvidence("liquidity", Decimal("1"), Decimal("1"), 50, 99, ())
    future = SpecialistEvidence("volatility", Decimal("1"), Decimal("1"), 101, 200, ())
    result = fuse_evidence((good, expired, future), now_ms=100, minimum_channels=1)
    assert result.valid
    assert result.valid_channels == ("trend",)
    assert set(result.rejected_channels) == {"liquidity", "volatility"}


def test_fusion_is_deterministic_and_disagreement_reduces_confidence():
    items = (
        SpecialistEvidence("trend", Decimal("0.8"), Decimal("1"), 1, 100, ()),
        SpecialistEvidence("liquidity", Decimal("0.6"), Decimal("1"), 1, 100, ()),
        SpecialistEvidence("volatility", Decimal("-0.8"), Decimal("1"), 1, 100, ()),
    )
    a = fuse_evidence(items, now_ms=50)
    b = fuse_evidence(items, now_ms=50)
    assert a == b
    assert a.valid
    assert a.confidence < 1


def test_fusion_rejects_duplicate_channels_and_bad_weights():
    item = SpecialistEvidence("trend", Decimal("0.5"), Decimal("1"), 1, 100, ())
    result = fuse_evidence((item, item), now_ms=50, minimum_channels=1)
    assert "trend" in result.rejected_channels
    with pytest.raises(ValueError):
        fuse_evidence((item,), now_ms=50, weights={"trend": "-1"}, minimum_channels=1)


def test_gate_only_emits_observe_or_candidate():
    good = tuple(
        SpecialistEvidence(name, Decimal("0.9"), Decimal("1"), 1, 100, ())
        for name in ("trend", "liquidity", "volatility")
    )
    fusion = fuse_evidence(good, now_ms=50)
    decision = evaluate_shadow_gate(fusion, candidate_threshold="0.2", minimum_confidence="0.5")
    assert decision.phase == "CANDIDATE"
    assert decision.eligible
    weak = evaluate_shadow_gate(fusion, candidate_threshold="1", minimum_confidence="0.5")
    assert weak.phase == "OBSERVE"
    assert weak.phase not in {"RISK_CHECKED", "EXECUTION_READY", "LIVE_AUTHORIZED"}


def test_invalid_fusion_cannot_become_candidate():
    invalid = fuse_evidence((), now_ms=50)
    assert evaluate_shadow_gate(invalid).phase == "OBSERVE"
    with pytest.raises(ValueError):
        build_specialist_evidence(sample_features(), classify_regime(sample_features()), ttl_ms=0)
