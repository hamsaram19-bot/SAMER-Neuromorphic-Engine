"""Research-only exit-policy simulation using causal ATR and OHLCV.

No exchange fills are modeled. If a stop and target are both touched in one
bar, the stop is assumed first. Funding credits are excluded; positive funding
costs are charged on full initial notional for a conservative staged-exit bound.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Iterable, Mapping

ZERO = Decimal("0")
BPS = Decimal("10000")
ATR_PERIOD = 14
MAX_HOLD_BARS = 8
POLICIES = {
    "fixed_8bar": {"kind": "fixed"},
    "atr_stop_1_5": {"kind": "stop", "stop_atr": Decimal("1.5")},
    "atr_bracket_1_0x1_5": {
        "kind": "bracket", "stop_atr": Decimal("1.0"), "target_atr": Decimal("1.5")
    },
    "staged_50pct_1r_trailing": {
        "kind": "staged", "stop_atr": Decimal("1.5"),
        "first_target_atr": Decimal("1.0"), "trail_atr": Decimal("1.0"),
    },
}
FEE_SCENARIOS_BPS = {
    "maker_maker": Decimal("4"),
    "maker_taker": Decimal("10"),
    "taker_taker": Decimal("16"),
}


def _d(value, field: str) -> Decimal:
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError(f"{field} must be finite")
    return result


def _atr(candles, index: int, period: int = ATR_PERIOD) -> Decimal | None:
    start = index - period + 1
    if start < 0:
        return None
    ranges = []
    for pos in range(start, index + 1):
        candle = candles[pos]
        previous_close = candles[pos - 1].close if pos > 0 else candle.open
        ranges.append(max(
            candle.high - candle.low,
            abs(candle.high - previous_close),
            abs(candle.low - previous_close),
        ))
    value = sum(ranges, ZERO) / Decimal(period)
    return value if value > 0 else None


def _funding_cost(events: tuple[dict, ...], symbol: str, sign: int,
                  entry_ms: int, exit_ms: int) -> Decimal:
    """Charge only adverse funding, on full initial notional (conservative)."""
    total = ZERO
    for event in events:
        if event["symbol"] != symbol:
            continue
        if entry_ms < event["time_ms"] < exit_ms:
            adverse_rate = event["rate"] * Decimal(sign)
            if adverse_rate > 0:
                total += adverse_rate * BPS
    return total


def _parse_funding(events: Iterable[Mapping]) -> tuple[dict, ...]:
    parsed, seen = [], set()
    for event in events:
        try:
            item = {
                "symbol": str(event["symbol"]),
                "time_ms": int(event["settleTime"]),
                "rate": _d(event["settleRate"], "settleRate"),
                "id": str(event["id"]),
            }
        except (KeyError, TypeError, ValueError, OverflowError):
            raise ValueError("malformed funding settlement record") from None
        if item["time_ms"] < 0 or (item["symbol"], item["id"]) in seen:
            raise ValueError("invalid or duplicate funding settlement")
        seen.add((item["symbol"], item["id"]))
        parsed.append(item)
    return tuple(sorted(parsed, key=lambda x: (x["time_ms"], x["id"])))


def _simulate_one(candles, signal_index: int, sign: int, atr: Decimal,
                  policy_name: str, funding: tuple[dict, ...]) -> dict | None:
    policy = POLICIES[policy_name]
    entry_index = signal_index + 1
    last_index = min(len(candles) - 1, entry_index + MAX_HOLD_BARS - 1)
    if entry_index >= len(candles):
        return None
    entry = candles[entry_index].open
    if entry <= 0:
        return None
    symbol = candles[entry_index].symbol
    risk = atr * policy.get("stop_atr", Decimal("1"))
    stop = entry - Decimal(sign) * risk
    target = None
    if policy["kind"] == "bracket":
        target = entry + Decimal(sign) * atr * policy["target_atr"]
    first_target = None
    if policy["kind"] == "staged":
        first_target = entry + Decimal(sign) * atr * policy["first_target_atr"]

    remaining = Decimal("1")
    realized_gross = ZERO
    partial_taken = False
    favorable_extreme = entry
    exit_reason = "time"
    actual_exit_index = last_index
    exit_price = candles[last_index].close

    if policy["kind"] == "fixed":
        realized_gross = Decimal(sign) * (exit_price - entry) / entry * BPS
        remaining = ZERO
    else:
        for index in range(entry_index, last_index + 1):
            bar = candles[index]
            # Conservative OHLC ordering: existing stop is tested before target.
            stop_hit = bar.low <= stop if sign > 0 else bar.high >= stop
            if stop_hit:
                # A gap beyond the stop is filled at the worse bar open, not at
                # the unattainable stop trigger price.
                if sign > 0:
                    exit_price = min(stop, bar.open)
                else:
                    exit_price = max(stop, bar.open)
                realized_gross += remaining * Decimal(sign) * (exit_price - entry) / entry * BPS
                remaining = ZERO
                exit_reason = "stop"
                actual_exit_index = index
                break

            if target is not None:
                target_hit = bar.high >= target if sign > 0 else bar.low <= target
                if target_hit:
                    exit_price = target
                    realized_gross += remaining * Decimal(sign) * (exit_price - entry) / entry * BPS
                    remaining = ZERO
                    exit_reason = "target"
                    actual_exit_index = index
                    break

            if first_target is not None and not partial_taken:
                first_hit = bar.high >= first_target if sign > 0 else bar.low <= first_target
                if first_hit:
                    tranche = Decimal("0.5")
                    realized_gross += tranche * Decimal(sign) * (first_target - entry) / entry * BPS
                    remaining -= tranche
                    partial_taken = True
                    # Breakeven is active from the next candle, avoiding intrabar look-ahead.
                    stop = entry

            # Trailing stop is updated only after this candle; it can trigger next bar.
            if policy["kind"] == "staged" and partial_taken and remaining > 0:
                favorable_extreme = max(favorable_extreme, bar.high) if sign > 0 else min(favorable_extreme, bar.low)
                trail = favorable_extreme - Decimal(sign) * atr * policy["trail_atr"]
                stop = max(stop, trail) if sign > 0 else min(stop, trail)

        if remaining > 0:
            realized_gross += remaining * Decimal(sign) * (exit_price - entry) / entry * BPS
            remaining = ZERO
            if exit_reason == "time":
                exit_reason = "time_after_partial" if partial_taken else "time"

    exit_time_ms = candles[actual_exit_index].open_time_ms + 900_000
    entry_time_ms = candles[entry_index].open_time_ms
    funding_cost = _funding_cost(funding, symbol, sign, entry_time_ms, exit_time_ms)
    return {
        "gross_bps": realized_gross,
        "funding_cost_bps": funding_cost,
        "exit_reason": exit_reason,
        "bars_held": actual_exit_index - entry_index + 1,
        "partial_taken": partial_taken,
        "signal_index": signal_index,
    }


def _summarize(rows: list[dict], fee: Decimal) -> dict:
    if not rows:
        return {
            "trades": 0, "average_gross_bps": None, "average_funding_cost_bps": None,
            "average_net_bps": None, "win_rate": None, "total_net_bps": "0",
        }
    nets = [r["gross_bps"] - fee - r["funding_cost_bps"] for r in rows]
    count = Decimal(len(rows))
    return {
        "trades": len(rows),
        "average_gross_bps": str(sum((r["gross_bps"] for r in rows), ZERO) / count),
        "average_funding_cost_bps": str(sum((r["funding_cost_bps"] for r in rows), ZERO) / count),
        "average_net_bps": str(sum(nets, ZERO) / count),
        "total_net_bps": str(sum(nets, ZERO)),
        "win_rate": str(Decimal(sum(x > 0 for x in nets)) / count),
        "exit_reasons": {
            reason: sum(r["exit_reason"] == reason for r in rows)
            for reason in sorted({r["exit_reason"] for r in rows})
        },
        "partial_exit_trades": sum(r["partial_taken"] for r in rows),
        "average_bars_held": str(sum((Decimal(r["bars_held"]) for r in rows), ZERO) / count),
    }


def evaluate_adaptive_exit_policies(
    candles: Iterable,
    records: Iterable,
    funding_events: Iterable[Mapping] = (),
    *,
    policies: tuple[str, ...] = tuple(POLICIES),
    fee_scenarios_bps: Mapping[str, Decimal] = FEE_SCENARIOS_BPS,
) -> dict:
    """Evaluate causal exit policies on replay CANDIDATE signals; no portfolio sizing."""
    candles, records = tuple(candles), tuple(records)
    if not candles or len(candles) != len(records):
        raise ValueError("non-empty equal-length candle and replay streams are required")
    if len({c.symbol for c in candles}) != 1:
        raise ValueError("one symbol per simulation stream is required")
    if any(candles[i].open_time_ms >= candles[i + 1].open_time_ms for i in range(len(candles) - 1)):
        raise ValueError("candles must be strictly chronological")
    if any(records[i].observed_at_ms != candles[i].open_time_ms + 900_000 for i in range(len(candles))):
        raise ValueError("replay timestamps must match candle-close timestamps")
    if not policies or any(name not in POLICIES for name in policies):
        raise ValueError("unknown or empty exit policy selection")
    fees = {str(k): _d(v, "fee") for k, v in fee_scenarios_bps.items()}
    if not fees or any(v < 0 for v in fees.values()):
        raise ValueError("fee scenarios must be non-negative")
    funding = _parse_funding(funding_events)
    symbol = candles[0].symbol
    if any(e["symbol"] != symbol for e in funding):
        raise ValueError("funding stream contains a different contract")

    signals = []
    skipped_atr = 0
    for index, record in enumerate(records):
        if record.gate.phase != "CANDIDATE":
            continue
        score = _d(record.fusion.score, "fusion score")
        if score == 0:
            continue
        atr = _atr(candles, index)
        if atr is None:
            skipped_atr += 1
            continue
        signals.append((index, 1 if score > 0 else -1, atr))

    report = {
        "symbol": symbol,
        "signal_count": len(signals),
        "skipped_missing_causal_atr": skipped_atr,
        "atr_period_bars": ATR_PERIOD,
        "max_holding_bars": MAX_HOLD_BARS,
        "fee_scenarios_bps_round_trip": {k: str(v) for k, v in fees.items()},
        "policies": {},
        "safety": {
            "orders_submitted": False, "database_modified": False,
            "model_promoted": False, "production_settings_changed": False,
            "execution_effect": "none_research_only",
        },
        "limitations": [
            "Next-candle open is a proxy, not an actual exchange fill.",
            "ATR uses only completed candles through the signal candle close.",
            "If stop and target are both touched in one OHLC bar, stop is assumed first.",
            "Trailing stops update after a bar and become active on the next bar.",
            "Funding credits are excluded; adverse funding is charged on full initial notional, including after staged partial exits.",
            "No spread, queue position, latency, market impact, measured slippage or liquidation model.",
            "Signals overlap; this is per-signal analysis, not a portfolio equity simulation.",
            "No parameter fitting or promotion is performed; results require untouched out-of-sample validation.",
        ],
    }
    for policy_name in policies:
        rows = []
        by_direction = defaultdict(list)
        for index, sign, atr in signals:
            row = _simulate_one(candles, index, sign, atr, policy_name, funding)
            if row is not None:
                rows.append(row)
                by_direction["LONG" if sign > 0 else "SHORT"].append(row)
        report["policies"][policy_name] = {
            "overall": {fee_name: _summarize(rows, fee) for fee_name, fee in fees.items()},
            "direction": {
                direction: {fee_name: _summarize(group, fee) for fee_name, fee in fees.items()}
                for direction, group in sorted(by_direction.items())
            },
            "evaluated_trades": len(rows),
            "coverage_skipped_no_entry": len(signals) - len(rows),
        }
    return report
