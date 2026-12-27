"""Deterministic multi-timeframe shadow replay over 15m OHLCV candles."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from samer.market.historical_data import HistoricalCandle
from samer.market.multiframe_features import MultiFrameFeatures, extract_multiframe_features
from samer.neuromorphic.evidence import SpecialistEvidence
from samer.neuromorphic.fusion import FusionResult, fuse_evidence
from samer.neuromorphic.multiframe_config import MultiFrameConfig
from samer.neuromorphic.multiframe_evidence import build_multiframe_evidence
from samer.neuromorphic.phase_gate import GateDecision, evaluate_shadow_gate


@dataclass(frozen=True)
class MultiFrameReplayRecord:
    symbol: str
    observed_at_ms: int
    features: MultiFrameFeatures
    specialists: tuple[SpecialistEvidence, ...]
    fusion: FusionResult
    gate: GateDecision


def replay_multiframe_shadow(
    candles: Iterable[HistoricalCandle],
    *,
    config: MultiFrameConfig = MultiFrameConfig(),
) -> tuple[MultiFrameReplayRecord, ...]:
    """One-pass causal replay. Every feature uses the current and prior candles only."""
    config.validate()
    history: list[HistoricalCandle] = []
    output: list[MultiFrameReplayRecord] = []
    symbol = None
    asset = None
    previous_time = None
    for candle in candles:
        if symbol is None:
            symbol, asset = candle.symbol, candle.asset
        elif candle.symbol != symbol or candle.asset != asset:
            raise ValueError("one replay stream must contain exactly one asset and symbol")
        if candle.interval != "15m":
            raise ValueError("multi-timeframe replay requires 15m base candles")
        if previous_time is not None and candle.open_time_ms - previous_time != 900_000:
            raise ValueError("15m replay input must be contiguous and chronological")
        history.append(candle)
        history = history[-64:]
        features = extract_multiframe_features(history, config=config)
        specialists = build_multiframe_evidence(features, config=config)
        fusion = fuse_evidence(
            specialists, now_ms=features.observed_at_ms,
            minimum_channels=config.minimum_channels,
            weights={"trend": "0.7", "flow_proxy": "0.3"},
        )
        gate = evaluate_shadow_gate(
            fusion, candidate_threshold=config.candidate_threshold,
            minimum_confidence=config.minimum_confidence,
        )
        output.append(MultiFrameReplayRecord(
            candle.symbol, features.observed_at_ms, features,
            specialists, fusion, gate,
        ))
        previous_time = candle.open_time_ms
    return tuple(output)
