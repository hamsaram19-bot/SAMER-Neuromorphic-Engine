"""Read-only directional and trade-excursion diagnostics for OHLCV shadow signals.

Signals are observed at candle close. Entries are modeled at a later candle open;
MAE/MFE use that candle's OHLC range. This is a research approximation, not fills.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Iterable


DEFAULT_HORIZONS = (1, 2, 4, 8)
DEFAULT_DELAYS = (0, 1)
DEFAULT_COSTS_BPS = (Decimal("2"), Decimal("5"))
VOLUME_BASELINE_BARS = 20


def _decimal(value, field: str) -> Decimal:
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError(f"{field} must be finite")
    return result


def _trend_bucket(return_bps: Decimal | None) -> str:
    if return_bps is None:
        return "unknown"
    strength = abs(return_bps)
    if strength < Decimal("8"):
        return "weak_abs_return_lt_8bps"
    if strength < Decimal("20"):
        return "moderate_abs_return_8_to_20bps"
    return "strong_abs_return_gte_20bps"


def _volume_ratio(candles, index: int) -> Decimal | None:
    start = index - VOLUME_BASELINE_BARS
    if start < 0:
        return None
    prior = candles[start:index]
    average = sum((c.volume for c in prior), Decimal("0")) / Decimal(len(prior))
    if average <= 0:
        return None
    return candles[index].volume / average


def _volume_bucket(ratio: Decimal | None) -> str:
    if ratio is None:
        return "unknown_or_zero_baseline"
    if ratio < Decimal("1"):
        return "below_prior_20bar_average"
    if ratio < Decimal("1.2"):
        return "average_to_1_2x_prior_average"
    return "at_least_1_2x_prior_average"


def _summarize(items: list[dict], cost_bps: Decimal) -> dict:
    if not items:
        return {
            "observations": 0, "wins_after_cost": 0, "win_rate_after_cost": None,
            "average_net_bps": None, "total_net_bps": "0",
            "average_mae_bps": None, "average_mfe_bps": None,
        }
    nets = [item["gross_close_return_bps"] - cost_bps for item in items]
    maes = [item["mae_bps"] for item in items]
    mfes = [item["mfe_bps"] for item in items]
    wins = sum(value > 0 for value in nets)
    count = Decimal(len(items))
    return {
        "observations": len(items),
        "wins_after_cost": wins,
        "win_rate_after_cost": str(Decimal(wins) / count),
        "average_net_bps": str(sum(nets, Decimal("0")) / count),
        "total_net_bps": str(sum(nets, Decimal("0"))),
        "average_mae_bps": str(sum(maes, Decimal("0")) / count),
        "average_mfe_bps": str(sum(mfes, Decimal("0")) / count),
    }


def evaluate_trade_excursion_diagnostics(
    candles: Iterable,
    records: Iterable,
    *,
    horizons: tuple[int, ...] = DEFAULT_HORIZONS,
    delays: tuple[int, ...] = DEFAULT_DELAYS,
    costs_bps: tuple[Decimal, ...] = DEFAULT_COSTS_BPS,
) -> dict:
    """Compare long/short, delayed entry, regime, trend/volume and holding horizons.

    At signal candle t close, delay=0 enters at t+1 open; delay=1 enters at
    t+2 open. Horizon=1 exits at that entry candle close. All labels are
    computed only from candles after the signal timestamp.
    """
    candles = tuple(candles)
    records = tuple(records)
    if not candles or len(candles) != len(records):
        raise ValueError("non-empty candles and equal-length replay records are required")
    if any(h <= 0 for h in horizons) or tuple(sorted(set(horizons))) != horizons:
        raise ValueError("horizons must be unique, positive and ascending")
    if any(d < 0 for d in delays) or tuple(sorted(set(delays))) != delays:
        raise ValueError("delays must be unique, non-negative and ascending")
    costs = tuple(_decimal(value, "cost") for value in costs_bps)
    if not costs or any(value < 0 for value in costs):
        raise ValueError("at least one non-negative cost scenario is required")
    if any(candles[i].open_time_ms >= candles[i + 1].open_time_ms for i in range(len(candles) - 1)):
        raise ValueError("candles must be strictly chronological")
    if len({c.symbol for c in candles}) != 1:
        raise ValueError("one symbol per diagnostic stream is required")
    if any(records[i].observed_at_ms != candles[i].open_time_ms + 900_000 for i in range(len(candles))):
        raise ValueError("replay timestamps must match candle-close timestamps")

    signals = []
    skipped_no_future = 0
    for index, record in enumerate(records):
        score = _decimal(record.fusion.score, "fusion score")
        if record.gate.phase != "CANDIDATE" or score == 0:
            continue
        direction = 1 if score > 0 else -1
        volume_ratio = _volume_ratio(candles, index)
        signals.append({
            "signal_index": index,
            "direction": "LONG" if direction > 0 else "SHORT",
            "direction_sign": direction,
            "regime": record.regime.label,
            "trend_bucket": _trend_bucket(record.features.return_bps),
            "volume_bucket": _volume_bucket(volume_ratio),
            "volume_ratio": volume_ratio,
        })

    output = {
        "method": "signal_at_close_next_open_entry_ohlc_excursion",
        "signal_count": len(signals),
        "horizons_candles": list(horizons),
        "entry_delays_candles_after_signal": list(delays),
        "volume_baseline_bars": VOLUME_BASELINE_BARS,
        "cost_sensitivity_bps": {},
        "coverage": {},
        "limitations": [
            "Entry is modeled at next candle open (or one additional candle later), not an exchange fill.",
            "OHLC does not reveal intrabar path; MAE/MFE are range extrema, not ordered execution paths.",
            "No spread, funding, fees beyond assumed cost, slippage, market impact or liquidation model.",
            "Signals may overlap; this is per-signal analysis, not a portfolio simulation.",
            "Weak/moderate/strong trend buckets use absolute signal-candle return thresholds of 8 and 20 bps.",
            "Volume ratio uses the prior 20 complete candles only; unavailable baselines are labeled unknown.",
        ],
        "orders_submitted": False,
        "database_modified": False,
        "model_promoted": False,
        "execution_effect": "none_shadow_research_only",
    }

    for delay in delays:
        for horizon in horizons:
            evaluated = []
            for signal in signals:
                entry_index = signal["signal_index"] + 1 + delay
                exit_index = entry_index + horizon - 1
                if exit_index >= len(candles):
                    skipped_no_future += 1
                    continue
                entry = candles[entry_index].open
                if entry <= 0:
                    continue
                window = candles[entry_index:exit_index + 1]
                sign = signal["direction_sign"]
                if sign > 0:
                    mae = max(Decimal("0"), (entry - min(c.low for c in window)) / entry * Decimal("10000"))
                    mfe = max(Decimal("0"), (max(c.high for c in window) - entry) / entry * Decimal("10000"))
                else:
                    mae = max(Decimal("0"), (max(c.high for c in window) - entry) / entry * Decimal("10000"))
                    mfe = max(Decimal("0"), (entry - min(c.low for c in window)) / entry * Decimal("10000"))
                gross = Decimal(sign) * (window[-1].close - entry) / entry * Decimal("10000")
                evaluated.append({
                    **signal, "entry_index": entry_index, "exit_index": exit_index,
                    "gross_close_return_bps": gross, "mae_bps": mae, "mfe_bps": mfe,
                })

            key = f"delay_{delay}_horizon_{horizon}"
            groupings = {
                "overall": {"all": evaluated},
                "direction": defaultdict(list),
                "regime": defaultdict(list),
                "trend_strength": defaultdict(list),
                "volume": defaultdict(list),
            }
            for item in evaluated:
                for dimension, field in (
                    ("direction", "direction"), ("regime", "regime"),
                    ("trend_strength", "trend_bucket"), ("volume", "volume_bucket"),
                ):
                    groupings[dimension][item[field]].append(item)
            output["cost_sensitivity_bps"].setdefault(str(costs[0]), {})[key] = {
                dimension: {
                    label: _summarize(group, costs[0])
                    for label, group in sorted(groups.items())
                }
                for dimension, groups in groupings.items()
            }
            for cost in costs[1:]:
                output["cost_sensitivity_bps"].setdefault(str(cost), {})[key] = {
                    dimension: {
                        label: _summarize(group, cost)
                        for label, group in sorted(groups.items())
                    }
                    for dimension, groups in groupings.items()
                }
            output["coverage"][key] = {
                "eligible_signals": len(signals),
                "evaluated": len(evaluated),
                "skipped_insufficient_future_data": len(signals) - len(evaluated),
            }
    output["coverage"]["total_skipped_across_delay_horizon_pairs"] = skipped_no_future
    output["early_vs_late_entry"] = {
        "definition": "early=next candle open; late=one additional 15m candle later open",
        "comparison_keys": [
            f"delay_{delay}_horizon_{horizon}"
            for delay in delays for horizon in horizons
        ],
    }
    output["holding_period_comparison"] = {
        "definition": "same signal cohort, exits after the specified number of 15m candles",
        "beyond_one_candle_horizons": [h for h in horizons if h > 1],
    }
    return output
