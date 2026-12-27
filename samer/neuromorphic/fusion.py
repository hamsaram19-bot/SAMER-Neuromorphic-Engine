"""Deterministic evidence fusion; confidence is a heuristic, not probability."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from samer.neuromorphic.evidence import SpecialistEvidence


@dataclass(frozen=True)
class FusionResult:
    score: Decimal
    confidence: Decimal
    valid_channels: tuple[str, ...]
    rejected_channels: tuple[str, ...]
    valid: bool
    reason_codes: tuple[str, ...]


def fuse_evidence(
    evidence: tuple[SpecialistEvidence, ...],
    *,
    now_ms: int,
    weights: dict[str, Decimal | str] | None = None,
    minimum_channels: int = 2,
) -> FusionResult:
    if now_ms < 0 or minimum_channels <= 0:
        raise ValueError("now_ms and minimum_channels must be positive")
    configured = weights or {}
    accepted: list[tuple[str, Decimal, Decimal]] = []
    rejected: list[str] = []
    reasons: list[str] = []
    seen: set[str] = set()
    for item in evidence:
        if item.channel in seen:
            rejected.append(item.channel)
            reasons.append("duplicate_channel")
            continue
        seen.add(item.channel)
        weight = Decimal(str(configured.get(item.channel, "1")))
        if not weight.is_finite() or weight <= 0:
            raise ValueError("fusion weights must be finite and positive")
        if (not item.value.is_finite() or abs(item.value) > 1
                or not item.confidence.is_finite() or not 0 <= item.confidence <= 1):
            rejected.append(item.channel)
            reasons.append("invalid_evidence_bounds")
            continue
        if item.observed_at_ms > now_ms or item.valid_until_ms < now_ms:
            rejected.append(item.channel)
            reasons.append("expired_or_future_evidence")
            continue
        if item.confidence <= 0:
            rejected.append(item.channel)
            reasons.append("zero_confidence")
            continue
        accepted.append((item.channel, item.value, weight * item.confidence))

    denominator = sum((weight for _, _, weight in accepted), Decimal("0"))
    if len(accepted) < minimum_channels or denominator == 0:
        return FusionResult(Decimal("0"), Decimal("0"),
                            tuple(name for name, _, _ in accepted), tuple(rejected),
                            False, tuple(dict.fromkeys(reasons + ["insufficient_valid_channels"])))
    score = sum((value * weight for _, value, weight in accepted), Decimal("0")) / denominator
    agreement = Decimal("1") - (
        sum((abs(value - score) * weight for _, value, weight in accepted), Decimal("0"))
        / denominator / Decimal("2")
    )
    coverage = min(Decimal("1"), Decimal(len(accepted)) / Decimal(max(minimum_channels, len(evidence))))
    confidence = max(Decimal("0"), min(Decimal("1"), agreement * coverage))
    return FusionResult(score, confidence, tuple(name for name, _, _ in accepted),
                        tuple(rejected), True, tuple(dict.fromkeys(reasons)))
