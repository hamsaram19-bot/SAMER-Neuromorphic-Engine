"""Read-only signal-quality and Toobit execution-cost attribution."""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Iterable, Mapping


# Official published Toobit Futures fees, expressed in basis points per side.
# VIP0 is the conservative public baseline when the account's actual VIP is unknown.
TOOBIT_FUTURES_FEES_BPS = {
    "VIP0": {"maker": Decimal("2"), "taker": Decimal("8")},
    "VIP1": {"maker": Decimal("2"), "taker": Decimal("6")},
    "VIP2": {"maker": Decimal("2"), "taker": Decimal("5")},
    "VIP3": {"maker": Decimal("1.4"), "taker": Decimal("4")},
    "VIP4": {"maker": Decimal("1.2"), "taker": Decimal("3.75")},
    "VIP5": {"maker": Decimal("1"), "taker": Decimal("3.5")},
    "VIP6": {"maker": Decimal("0.8"), "taker": Decimal("3.15")},
    "VIP7": {"maker": Decimal("0.6"), "taker": Decimal("3")},
}
SCORE_BANDS = (
    (Decimal("0.25"), Decimal("0.40"), "0.25_to_lt_0.40"),
    (Decimal("0.40"), Decimal("0.60"), "0.40_to_lt_0.60"),
    (Decimal("0.60"), Decimal("0.80"), "0.60_to_lt_0.80"),
    (Decimal("0.80"), Decimal("1.0000000001"), "0.80_to_1.00"),
)


def _dec(value, field: str) -> Decimal:
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError(f"{field} must be finite")
    return result


def _score_band(score: Decimal) -> str:
    strength = abs(score)
    for lower, upper, label in SCORE_BANDS:
        if lower <= strength < upper:
            return label
    return "outside_candidate_score_bands"


def _parse_funding(events: Iterable[Mapping]) -> tuple[dict, ...]:
    parsed = []
    seen = set()
    for event in events:
        try:
            symbol = str(event["symbol"])
            settle_ms = int(event["settleTime"])
            rate = _dec(event["settleRate"], "settleRate")
            event_id = str(event["id"])
            funding_type = int(event.get("fundingType", 0))
            period = str(event.get("period", "unknown"))
        except (KeyError, TypeError, ValueError, OverflowError):
            raise ValueError("malformed Toobit funding settlement record") from None
        if settle_ms < 0 or funding_type not in (0, 1):
            raise ValueError("invalid Toobit funding settlement metadata")
        identity = (symbol, event_id)
        if identity in seen:
            raise ValueError("duplicate Toobit funding settlement id")
        seen.add(identity)
        parsed.append({
            "symbol": symbol, "settle_time_ms": settle_ms, "rate": rate,
            "id": event_id, "funding_type": funding_type, "period": period,
        })
    return tuple(sorted(parsed, key=lambda item: (item["settle_time_ms"], item["id"])))


def _summary(rows: list[dict], fee_bps: Decimal) -> dict:
    if not rows:
        return {
            "observations": 0, "wins_after_fee_and_funding": 0,
            "win_rate_after_fee_and_funding": None, "average_gross_bps": None,
            "average_funding_cost_bps": None, "average_net_before_slippage_bps": None,
            "total_net_before_slippage_bps": "0",
            "break_even_extra_round_trip_slippage_bps": None,
        }
    nets = [row["gross_bps"] - fee_bps - row["funding_cost_bps"] for row in rows]
    wins = sum(value > 0 for value in nets)
    count = Decimal(len(rows))
    return {
        "observations": len(rows),
        "wins_after_fee_and_funding": wins,
        "win_rate_after_fee_and_funding": str(Decimal(wins) / count),
        "average_gross_bps": str(sum((r["gross_bps"] for r in rows), Decimal("0")) / count),
        "average_funding_cost_bps": str(sum((r["funding_cost_bps"] for r in rows), Decimal("0")) / count),
        "average_net_before_slippage_bps": str(sum(nets, Decimal("0")) / count),
        "total_net_before_slippage_bps": str(sum(nets, Decimal("0"))),
        # Positive value is the maximum additional round-trip slippage budget
        # before this subgroup's average net reaches zero.
        "break_even_extra_round_trip_slippage_bps": str(sum(nets, Decimal("0")) / count),
    }


def evaluate_toobit_execution_costs(
    candles: Iterable,
    records: Iterable,
    funding_events: Iterable[Mapping],
    *,
    horizons: tuple[int, ...] = (1, 2, 4, 8),
    delays: tuple[int, ...] = (0, 1),
    fee_tier: str = "VIP0",
) -> dict:
    """Attribute directional score quality, published fees and settled funding.

    Signal at candle close; entry at next open plus optional delay. Exit at the
    selected holding candle close. Funding settlements are counted only strictly
    inside (entry_time, exit_time); exact boundary events are excluded because
    their ordering relative to entry/exit cannot be established from OHLCV.
    """
    candles, records = tuple(candles), tuple(records)
    if not candles or len(candles) != len(records):
        raise ValueError("non-empty equal-length candle and replay streams are required")
    if fee_tier not in TOOBIT_FUTURES_FEES_BPS:
        raise ValueError("unsupported Toobit VIP fee tier")
    if tuple(sorted(set(horizons))) != horizons or any(h <= 0 for h in horizons):
        raise ValueError("horizons must be unique positive ascending integers")
    if tuple(sorted(set(delays))) != delays or any(d < 0 for d in delays):
        raise ValueError("delays must be unique non-negative ascending integers")
    if len({c.symbol for c in candles}) != 1:
        raise ValueError("one symbol per diagnostic stream is required")
    if any(candles[i].open_time_ms >= candles[i + 1].open_time_ms for i in range(len(candles)-1)):
        raise ValueError("candles must be strictly chronological")
    if any(records[i].observed_at_ms != candles[i].open_time_ms + 900_000 for i in range(len(candles))):
        raise ValueError("replay timestamps must match candle-close timestamps")

    symbol = candles[0].symbol
    funding = _parse_funding(funding_events)
    if any(event["symbol"] != symbol for event in funding):
        raise ValueError("funding records contain a different contract symbol")
    fees = TOOBIT_FUTURES_FEES_BPS[fee_tier]
    fee_modes = {
        "maker_open_maker_close": fees["maker"] * 2,
        "maker_open_taker_close": fees["maker"] + fees["taker"],
        "taker_open_taker_close": fees["taker"] * 2,
    }

    signals = []
    for index, record in enumerate(records):
        if record.gate.phase != "CANDIDATE":
            continue
        score = _dec(record.fusion.score, "fusion score")
        if score == 0:
            continue
        signals.append({
            "index": index,
            "direction": "LONG" if score > 0 else "SHORT",
            "sign": 1 if score > 0 else -1,
            "score": score,
            "score_band": _score_band(score),
        })

    output = {
        "symbol": symbol,
        "fee_tier_assumption": fee_tier,
        "published_fee_bps_per_side": {"maker": str(fees["maker"]), "taker": str(fees["taker"])},
        "round_trip_fee_scenarios_bps": {k: str(v) for k, v in fee_modes.items()},
        "signal_count": len(signals),
        "funding_settlements_in_feed": len(funding),
        "funding_type_0_regular": sum(e["funding_type"] == 0 for e in funding),
        "funding_type_1_special_dividend": sum(e["funding_type"] == 1 for e in funding),
        "funding_feed_oldest_settlement_ms": min((e["settle_time_ms"] for e in funding), default=None),
        "funding_feed_newest_settlement_ms": max((e["settle_time_ms"] for e in funding), default=None),
        "cost_sensitivity": {},
        "limitations": [
            "VIP0 is a published reference assumption, not the user's verified account fee tier.",
            "Maker/taker scenarios are fee cases, not predictions of fill type.",
            "Funding uses public settled contract rates; actual account funding depends on position notional at settlement.",
            "Settlement events exactly at entry or exit are excluded because OHLCV cannot resolve event ordering.",
            "Historical spread, queue position, latency, market impact and actual slippage are unavailable and excluded.",
            "Signals overlap; metrics are per-signal and are not portfolio PnL.",
            "OHLCV entry at next open is a proxy, not an actual exchange fill.",
            "This historical sample is previously reviewed and is not the prospective holdout.",
        ],
        "orders_submitted": False,
        "database_modified": False,
        "model_promoted": False,
        "production_settings_changed": False,
    }

    for delay in delays:
        for horizon in horizons:
            evaluated = []
            for signal in signals:
                entry_index = signal["index"] + 1 + delay
                exit_index = entry_index + horizon - 1
                if exit_index >= len(candles):
                    continue
                entry = candles[entry_index].open
                if entry <= 0:
                    continue
                exit_candle = candles[exit_index]
                gross = Decimal(signal["sign"]) * (exit_candle.close - entry) / entry * Decimal("10000")
                entry_ms = candles[entry_index].open_time_ms
                exit_ms = exit_candle.open_time_ms + 900_000
                funding_cost = Decimal("0")
                funding_count = 0
                for event in funding:
                    if entry_ms < event["settle_time_ms"] < exit_ms:
                        rate_cost = event["rate"] if signal["sign"] > 0 else -event["rate"]
                        funding_cost += rate_cost * Decimal("10000")
                        funding_count += 1
                evaluated.append({
                    **signal, "gross_bps": gross, "funding_cost_bps": funding_cost,
                    "funding_events": funding_count,
                })

            key = f"delay_{delay}_horizon_{horizon}"
            groupings = {
                "overall": {"all": evaluated},
                "direction": defaultdict(list),
                "score_strength": defaultdict(list),
            }
            for row in evaluated:
                groupings["direction"][row["direction"]].append(row)
                groupings["score_strength"][row["score_band"]].append(row)
            output["cost_sensitivity"][key] = {
                mode: {
                    dimension: {
                        label: _summary(group, fee)
                        for label, group in sorted(groups.items())
                    }
                    for dimension, groups in groupings.items()
                }
                for mode, fee in fee_modes.items()
            }
            output["cost_sensitivity"][key]["funding_coverage"] = {
                "evaluated": len(evaluated),
                "signals_with_funding_settlement": sum(r["funding_events"] > 0 for r in evaluated),
                "settlement_events_counted": sum(r["funding_events"] for r in evaluated),
                "note": "settlement events strictly inside the modeled holding interval",
            }
    output["fee_tier_sensitivity"] = {
        tier: {
            "maker_round_trip_bps": str(values["maker"] * 2),
            "taker_round_trip_bps": str(values["taker"] * 2),
        }
        for tier, values in TOOBIT_FUTURES_FEES_BPS.items()
    }
    output["slippage_policy"] = {
        "measured_slippage_available": False,
        "included_in_net_results": False,
        "interpretation": "net results are before slippage; break_even_extra_round_trip_slippage_bps is the remaining average budget",
    }
    return output
