"""Deterministic historical replay for the shadow inference pipeline."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable

from samer.exchange.order_book import OrderBookSnapshot
from samer.exchange.order_book_metrics import compute_order_book_metrics
from samer.market.features import MarketFeatures, extract_market_features
from samer.market.regime import RegimeAssessment, classify_regime
from samer.neuromorphic.evidence import SpecialistEvidence, build_specialist_evidence
from samer.neuromorphic.fusion import FusionResult, fuse_evidence
from samer.neuromorphic.phase_gate import GateDecision, evaluate_shadow_gate


@dataclass(frozen=True)
class ReplayConfig:
    history_size: int = 32
    evidence_ttl_ms: int = 5_000
    minimum_channels: int = 2
    trend_threshold_bps: Decimal = Decimal("8")
    high_volatility_bps: Decimal = Decimal("20")
    candidate_threshold: Decimal = Decimal("0.25")
    minimum_confidence: Decimal = Decimal("0.5")
    max_spread_bps: Decimal = Decimal("20")
    volume_surge_ratio: Decimal = Decimal("1.2")


@dataclass(frozen=True)
class ReplayRecord:
    symbol: str
    observed_at_ms: int
    features: MarketFeatures
    regime: RegimeAssessment
    specialists: tuple[SpecialistEvidence, ...]
    fusion: FusionResult
    gate: GateDecision


def replay_shadow(
    snapshots: Iterable[OrderBookSnapshot],
    *,
    config: ReplayConfig = ReplayConfig(),
) -> tuple[ReplayRecord, ...]:
    """Replay one symbol in strictly increasing event-time order.

    Each output at t uses only the current snapshot and earlier snapshots.
    The function is pure: it makes no network calls and writes no persistent state.
    """
    if config.history_size <= 0 or config.evidence_ttl_ms <= 0 or config.minimum_channels <= 0:
        raise ValueError("history_size, evidence_ttl_ms and minimum_channels must be positive")
    for value in (config.trend_threshold_bps, config.high_volatility_bps,
                  config.candidate_threshold, config.minimum_confidence, config.max_spread_bps,
                  config.volume_surge_ratio):
        if not value.is_finite():
            raise ValueError("replay thresholds must be finite")
    if (config.trend_threshold_bps < 0 or config.high_volatility_bps < 0
            or not 0 <= config.candidate_threshold <= 1
            or not 0 <= config.minimum_confidence <= 1 or config.max_spread_bps < 0
            or config.volume_surge_ratio <= 1):
        raise ValueError("replay thresholds are outside allowed bounds")

    output: list[ReplayRecord] = []
    symbol: str | None = None
    previous_timestamp: int | None = None
    previous_mid: Decimal | None = None
    returns: list[Decimal] = []

    for snapshot in snapshots:
        if symbol is None:
            symbol = snapshot.symbol
        elif snapshot.symbol != symbol:
            raise ValueError("one replay stream must contain exactly one symbol")
        if previous_timestamp is not None and snapshot.timestamp_ms <= previous_timestamp:
            raise ValueError("snapshot timestamps must be strictly increasing")

        metrics = compute_order_book_metrics(snapshot, max_spread_bps=config.max_spread_bps)
        features = extract_market_features(
            metrics, previous_mid=previous_mid,
            prior_returns_bps=tuple(returns), max_history=config.history_size,
        )
        regime = classify_regime(
            features, trend_threshold_bps=config.trend_threshold_bps,
            high_volatility_bps=config.high_volatility_bps,
        )
        specialists = build_specialist_evidence(features, regime, ttl_ms=config.evidence_ttl_ms)
        fusion = fuse_evidence(
            specialists, now_ms=snapshot.timestamp_ms,
            minimum_channels=config.minimum_channels,
        )
        gate = evaluate_shadow_gate(
            fusion, candidate_threshold=config.candidate_threshold,
            minimum_confidence=config.minimum_confidence,
        )
        output.append(ReplayRecord(
            snapshot.symbol, snapshot.timestamp_ms, features, regime,
            specialists, fusion, gate,
        ))
        if features.return_bps is not None:
            returns.append(features.return_bps)
            returns = returns[-config.history_size:]
        previous_mid = metrics.mid_price
        previous_timestamp = snapshot.timestamp_ms
    return tuple(output)
