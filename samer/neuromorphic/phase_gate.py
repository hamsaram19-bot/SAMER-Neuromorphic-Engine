"""Shadow phase gate. It cannot authorize risk checks or exchange execution."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from samer.neuromorphic.fusion import FusionResult


@dataclass(frozen=True)
class GateDecision:
    phase: str
    eligible: bool
    score: Decimal
    confidence: Decimal
    reason_codes: tuple[str, ...]


def evaluate_shadow_gate(
    fusion: FusionResult,
    *,
    candidate_threshold: Decimal | str = Decimal("0.25"),
    minimum_confidence: Decimal | str = Decimal("0.5"),
) -> GateDecision:
    threshold = Decimal(str(candidate_threshold))
    min_conf = Decimal(str(minimum_confidence))
    if (not threshold.is_finite() or not 0 <= threshold <= 1
            or not min_conf.is_finite() or not 0 <= min_conf <= 1):
        raise ValueError("gate thresholds must be between zero and one")
    if not fusion.valid:
        return GateDecision("OBSERVE", False, fusion.score, fusion.confidence,
                            tuple(dict.fromkeys(fusion.reason_codes + ("fusion_invalid",))))
    eligible = abs(fusion.score) >= threshold and fusion.confidence >= min_conf
    if eligible:
        return GateDecision("CANDIDATE", True, fusion.score, fusion.confidence,
                            tuple(dict.fromkeys(fusion.reason_codes + ("shadow_candidate_only",))))
    return GateDecision("OBSERVE", False, fusion.score, fusion.confidence,
                        tuple(dict.fromkeys(fusion.reason_codes + ("candidate_threshold_not_met",))))
