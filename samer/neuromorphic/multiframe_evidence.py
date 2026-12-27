"""Evidence channels for multi-timeframe trend and OHLCV flow proxies."""
from __future__ import annotations

from decimal import Decimal

from samer.market.multiframe_features import MultiFrameFeatures
from samer.neuromorphic.evidence import SpecialistEvidence
from samer.neuromorphic.multiframe_config import MultiFrameConfig


def build_multiframe_evidence(
    features: MultiFrameFeatures, *, config: MultiFrameConfig,
) -> tuple[SpecialistEvidence, SpecialistEvidence]:
    config.validate()
    observed = features.observed_at_ms
    expiry = observed + config.evidence_ttl_ms
    trend_reasons = (
        "15m_1h_4h_completed_bar_alignment",
        "high_volatility_confidence_reduction",
    )
    flow_reasons = (
        "close_location_times_quote_turnover_proxy",
        "not_true_aggressor_side_order_flow",
    )
    flow_value = (
        Decimal("1") if features.flow_pressure_proxy > 0
        else Decimal("-1") if features.flow_pressure_proxy < 0
        else Decimal("0")
    )
    return (
        SpecialistEvidence(
            "trend", features.trend_score, features.trend_confidence,
            observed, expiry, trend_reasons,
        ),
        SpecialistEvidence(
            "flow_proxy", flow_value, features.flow_confidence,
            observed, expiry, flow_reasons,
        ),
    )
