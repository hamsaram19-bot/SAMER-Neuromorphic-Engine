"""Shadow replay for OHLCV candles without fabricating order-book observations."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable

from samer.market.features import MarketFeatures
from samer.market.historical_data import HistoricalCandle
from samer.market.regime import RegimeAssessment, classify_regime
from samer.neuromorphic.evidence import SpecialistEvidence
from samer.neuromorphic.candle_evidence import build_candle_evidence
from samer.neuromorphic.fusion import FusionResult, fuse_evidence
from samer.neuromorphic.phase_gate import GateDecision, evaluate_shadow_gate
from samer.neuromorphic.replay import ReplayConfig


@dataclass(frozen=True)
class CandleReplayRecord:
    symbol: str
    observed_at_ms: int
    features: MarketFeatures
    regime: RegimeAssessment
    specialists: tuple[SpecialistEvidence, ...]
    fusion: FusionResult
    gate: GateDecision


def replay_candles_shadow(
    candles: Iterable[HistoricalCandle], *, config: ReplayConfig = ReplayConfig(),
) -> tuple[CandleReplayRecord, ...]:
    """Replay close-to-close features using only current/prior OHLCV rows.

    No synthetic bid/ask or depth is created. The directional channels are
    multi-horizon trend and volume confirmation; volatility is a risk modifier.
    """
    if config.history_size <= 0 or config.evidence_ttl_ms <= 0 or config.minimum_channels <= 0:
        raise ValueError("history_size, evidence_ttl_ms and minimum_channels must be positive")
    if (not config.volume_surge_ratio.is_finite()
            or config.volume_surge_ratio <= 1):
        raise ValueError("volume_surge_ratio must be finite and greater than one")
    symbol: str | None = None
    previous_time: int | None = None
    previous_close: Decimal | None = None
    returns: list[Decimal] = []
    prior_candles: list[HistoricalCandle] = []
    output: list[CandleReplayRecord] = []

    for candle in candles:
        if symbol is None:
            symbol = candle.symbol
        elif candle.symbol != symbol:
            raise ValueError("one candle replay stream must contain exactly one symbol")
        if previous_time is not None and candle.open_time_ms <= previous_time:
            raise ValueError("candle timestamps must be strictly increasing")
        if previous_close is not None:
            ret = (candle.close - previous_close) / previous_close * Decimal("10000")
            returns.append(ret)
            returns = returns[-config.history_size:]
        else:
            ret = None
        volatility = (
            sum((abs(value) for value in returns), Decimal("0")) / Decimal(len(returns))
            if returns else None
        )
        features = MarketFeatures(
            symbol=candle.symbol,
            observed_at_ms=candle.open_time_ms + 900_000,
            mid_price=candle.close,
            spread_bps=Decimal("0"),
            depth_imbalance=Decimal("0"),
            visible_bid_quantity=Decimal("0"),
            visible_ask_quantity=Decimal("0"),
            return_bps=ret,
            mean_abs_return_bps=volatility,
            valid=candle.close.is_finite() and candle.close > 0,
            reason_codes=("ohlcv_only_no_order_book",),
        )
        regime = classify_regime(
            features, trend_threshold_bps=config.trend_threshold_bps,
            high_volatility_bps=config.high_volatility_bps,
        )
        specialists = build_candle_evidence(
            candle, prior_candles, features, regime, config=config,
        )
        fusion = fuse_evidence(
            specialists, now_ms=candle.open_time_ms + 900_000,
            minimum_channels=max(2, config.minimum_channels),
        )
        gate = evaluate_shadow_gate(
            fusion, candidate_threshold=config.candidate_threshold,
            minimum_confidence=config.minimum_confidence,
        )
        output.append(CandleReplayRecord(
            candle.symbol, features.observed_at_ms, features, regime,
            specialists, fusion, gate,
        ))
        previous_close = candle.close
        previous_time = candle.open_time_ms
        prior_candles.append(candle)
        prior_candles = prior_candles[-32:]
    return tuple(output)
