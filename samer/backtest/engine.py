"""Causal OHLCV backtest engine with explicit execution-cost assumptions.

Signals are observed only after a candle closes and can enter no earlier than
the next candle open. Intrabar stop/target ambiguity is resolved pessimistically.
This is a research simulator, not an exchange fill emulator.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from decimal import Decimal, ROUND_DOWN
from typing import Iterable

from samer.market.historical_data import HistoricalCandle
from samer.neuromorphic.candle_replay import replay_candles_shadow
from samer.neuromorphic.replay import ReplayConfig

D = Decimal
BPS = D("10000")


@dataclass(frozen=True)
class FundingEvent:
    symbol: str
    timestamp_ms: int
    rate: Decimal
    mark_price: Decimal


@dataclass(frozen=True)
class ContractRules:
    """Current Toobit linear-contract filters, expressed in exchange units."""
    contract_multiplier: Decimal = D("1")
    min_underlying_qty: Decimal = D("0")
    underlying_step_size: Decimal = D("0.00000001")
    contract_qty_precision: Decimal = D("0.00000001")
    min_notional_usdt: Decimal = D("0")
    max_underlying_qty: Decimal | None = None


@dataclass(frozen=True)
class BacktestConfig:
    initial_equity: Decimal = D("10000")
    risk_per_trade_pct: Decimal = D("0.5")
    max_leverage: Decimal = D("3")
    stop_loss_pct: Decimal = D("0.5")
    take_profit_pct: Decimal = D("1.0")
    fee_bps_per_side: Decimal = D("2")
    spread_bps_per_side: Decimal = D("1")
    slippage_bps_per_side: Decimal = D("1")
    warmup_bars: int = 96
    test_window_bars: int = 672
    contract_rules: ContractRules | None = None
    replay: ReplayConfig = ReplayConfig()


@dataclass(frozen=True)
class BacktestTrade:
    symbol: str
    side: str
    entry_time_ms: int
    exit_time_ms: int
    entry_price: Decimal
    exit_price: Decimal
    quantity: Decimal
    notional: Decimal
    leverage_at_entry: Decimal
    gross_pnl: Decimal
    entry_fee: Decimal
    exit_fee: Decimal
    funding_payment: Decimal
    net_pnl: Decimal
    return_on_initial_risk_pct: Decimal
    exit_reason: str
    holding_bars: int
    contract_quantity: Decimal
    contract_multiplier: Decimal


@dataclass(frozen=True)
class BacktestMetrics:
    observations: int
    trades: int
    wins: int
    losses: int
    win_rate_pct: Decimal | None
    gross_pnl: Decimal
    fees_paid: Decimal
    funding_paid: Decimal
    net_pnl: Decimal
    return_pct: Decimal
    profit_factor: Decimal | None
    expectancy_per_trade: Decimal | None
    max_drawdown_pct: Decimal
    average_holding_bars: Decimal | None
    exposure_limited_entries: int
    exchange_rule_rejected_entries: int
    quantity_rounded_entries: int


@dataclass(frozen=True)
class BacktestFold:
    fold_index: int
    first_test_time_ms: int
    last_test_time_ms: int
    observations: int
    trades: int
    net_pnl: Decimal
    win_rate_pct: Decimal | None


@dataclass(frozen=True)
class ValidationAssessment:
    status: str
    positive_fold_ratio: Decimal
    reason_codes: tuple[str, ...]


@dataclass(frozen=True)
class BacktestReport:
    symbol: str
    interval: str
    source_classification: str
    execution_model: str
    config: BacktestConfig
    metrics: BacktestMetrics
    validation: ValidationAssessment
    trades: tuple[BacktestTrade, ...]
    folds: tuple[BacktestFold, ...]
    equity_curve: tuple[tuple[int, Decimal], ...]
    data_limitations: tuple[str, ...]


@dataclass
class _Position:
    side: int
    entry_index: int
    entry_time_ms: int
    entry_price: Decimal
    quantity: Decimal
    notional: Decimal
    stop_price: Decimal
    target_price: Decimal
    entry_fee: Decimal
    risk_cash: Decimal
    leverage_at_entry: Decimal
    funding_payment: Decimal = D("0")
    contract_quantity: Decimal = D("0")
    contract_multiplier: Decimal = D("1")


def _validate_config(c: BacktestConfig) -> None:
    positive = (c.initial_equity, c.max_leverage, c.stop_loss_pct, c.take_profit_pct)
    if any(not x.is_finite() or x <= 0 for x in positive):
        raise ValueError("equity, leverage, stop loss and take profit must be finite and positive")
    nonnegative = (c.fee_bps_per_side, c.spread_bps_per_side, c.slippage_bps_per_side)
    if any(not x.is_finite() or x < 0 for x in nonnegative):
        raise ValueError("execution costs must be finite and non-negative")
    if not c.risk_per_trade_pct.is_finite() or not D("0") < c.risk_per_trade_pct <= D("5"):
        raise ValueError("risk_per_trade_pct must be in (0, 5]")
    if c.stop_loss_pct >= D("100") or c.take_profit_pct >= D("100"):
        raise ValueError("stop loss and take profit must be below 100 percent")
    if c.warmup_bars < 1 or c.test_window_bars < 1:
        raise ValueError("warmup and test window must be positive")
    if c.contract_rules is not None:
        r = c.contract_rules
        positive_rules = (r.contract_multiplier, r.underlying_step_size, r.contract_qty_precision)
        if any(not x.is_finite() or x <= 0 for x in positive_rules):
            raise ValueError("contract multiplier and quantity increments must be finite and positive")
        nonnegative_rules = (r.min_underlying_qty, r.min_notional_usdt)
        if any(not x.is_finite() or x < 0 for x in nonnegative_rules):
            raise ValueError("contract minimum quantity/notional must be finite and non-negative")
        if r.max_underlying_qty is not None and (
            not r.max_underlying_qty.is_finite() or r.max_underlying_qty <= 0
        ):
            raise ValueError("contract maximum underlying quantity must be positive")
        if r.max_underlying_qty is not None and r.min_underlying_qty > r.max_underlying_qty:
            raise ValueError("contract minimum quantity exceeds maximum")


def _adverse_fill(raw_price: Decimal, side: int, *, entry: bool, adverse_bps: Decimal) -> Decimal:
    # side=+1 long, -1 short. Entry buys for long / sells for short;
    # exit does the opposite, so adverse direction reverses.
    direction = side if entry else -side
    return raw_price * (D("1") + D(direction) * adverse_bps / BPS)


def _metrics(trades: list[BacktestTrade], observations: int, equity_curve,
             initial_equity: Decimal, exposure_limited: int,
             exchange_rejected: int, quantity_rounded: int) -> BacktestMetrics:
    wins = [t for t in trades if t.net_pnl > 0]
    losses = [t for t in trades if t.net_pnl < 0]
    gross_profit = sum((t.net_pnl for t in wins), D("0"))
    gross_loss = -sum((t.net_pnl for t in losses), D("0"))
    total_net = sum((t.net_pnl for t in trades), D("0"))
    peak = initial_equity
    max_dd = D("0")
    for _, equity in equity_curve:
        peak = max(peak, equity)
        if peak > 0:
            max_dd = max(max_dd, (peak - equity) / peak * D("100"))
    final_equity = equity_curve[-1][1] if equity_curve else initial_equity
    return BacktestMetrics(
        observations=observations, trades=len(trades), wins=len(wins), losses=len(losses),
        win_rate_pct=(D(len(wins)) / D(len(trades)) * D("100")) if trades else None,
        gross_pnl=sum((t.gross_pnl for t in trades), D("0")),
        fees_paid=sum((t.entry_fee + t.exit_fee for t in trades), D("0")),
        funding_paid=sum((t.funding_payment for t in trades), D("0")),
        net_pnl=total_net,
        return_pct=(final_equity / initial_equity - D("1")) * D("100"),
        profit_factor=(gross_profit / gross_loss if gross_loss else (None if not gross_profit else D("Infinity"))),
        expectancy_per_trade=(total_net / D(len(trades))) if trades else None,
        max_drawdown_pct=max_dd,
        average_holding_bars=(sum((D(t.holding_bars) for t in trades), D("0")) / D(len(trades))) if trades else None,
        exposure_limited_entries=exposure_limited,
        exchange_rule_rejected_entries=exchange_rejected,
        quantity_rounded_entries=quantity_rounded,
    )


def run_historical_backtest(
    candles: Iterable[HistoricalCandle],
    *,
    config: BacktestConfig = BacktestConfig(),
    funding_events: Iterable[FundingEvent] = (),
    source_classification: str = "unverified_research_ohlcv",
) -> BacktestReport:
    """Run one-symbol, one-position-at-a-time causal backtest.

    A signal at candle close t is entered at candle t+1 open. Funding events
    must be timestamped at candle boundaries and include a mark price. If both
    stop and target are touched in one candle, stop loss is assumed first.
    """
    _validate_config(config)
    data = tuple(candles)
    if len(data) <= config.warmup_bars + 1:
        raise ValueError("dataset must exceed warmup by at least two candles")
    symbol, interval = data[0].symbol, data[0].interval
    if interval != "15m":
        raise ValueError("this engine version supports validated 15m candles only")
    asset = data[0].asset
    if any(c.symbol != symbol or c.asset != asset or c.interval != interval for c in data):
        raise ValueError("one backtest must contain exactly one asset, symbol and interval")
    for candle in data:
        if candle.open_time_ms < 0 or candle.open_time_ms % 900_000:
            raise ValueError("candle timestamps must be non-negative and 15m-aligned")
        values = (candle.open, candle.high, candle.low, candle.close, candle.volume)
        if any(not isinstance(value, Decimal) or not value.is_finite() for value in values):
            raise ValueError("OHLCV fields must be finite Decimal values")
        if min(candle.open, candle.high, candle.low, candle.close) <= 0 or candle.volume < 0:
            raise ValueError("OHLC prices must be positive and volume non-negative")
        if candle.high < max(candle.open, candle.close, candle.low) or candle.low > min(candle.open, candle.close, candle.high):
            raise ValueError("inconsistent OHLC bounds")
    for a, b in zip(data, data[1:]):
        if b.open_time_ms - a.open_time_ms != 900_000:
            raise ValueError("backtest candles must be contiguous 15m rows")

    funding = tuple(sorted(funding_events, key=lambda x: x.timestamp_ms))
    for event in funding:
        if event.symbol != symbol or event.timestamp_ms < 0 or event.timestamp_ms % 900_000:
            raise ValueError("funding event symbol/time must match and align to 15m boundary")
        if not event.rate.is_finite() or not event.mark_price.is_finite() or event.mark_price <= 0:
            raise ValueError("funding rate and mark price must be finite; mark price positive")
    # Toobit can publish a regular settlement and a special-dividend funding
    # record at the same timestamp; preserve and apply both records.
    records = replay_candles_shadow(data, config=config.replay)
    cash = config.initial_equity
    position: _Position | None = None
    pending_side: int | None = None
    trades: list[BacktestTrade] = []
    equity_curve: list[tuple[int, Decimal]] = []
    exposure_limited = 0
    exchange_rejected = 0
    quantity_rounded = 0
    funding_index = 0
    fold_trades: dict[int, list[BacktestTrade]] = {}
    fold_ranges: list[tuple[int, int, int]] = []
    test_end = config.warmup_bars
    fold_id = 0
    while test_end < len(data) - 1:
        end = min(test_end + config.test_window_bars, len(data) - 1)
        fold_ranges.append((fold_id, test_end, end))
        fold_id += 1
        test_end = end

    adverse_bps = config.spread_bps_per_side + config.slippage_bps_per_side
    for i in range(config.warmup_bars, len(data)):
        candle = data[i]
        # Enter only from a signal generated at the preceding candle close.
        if position is None and pending_side is not None and i < len(data):
            entry = _adverse_fill(candle.open, pending_side, entry=True, adverse_bps=adverse_bps)
            risk_cash = cash * config.risk_per_trade_pct / D("100")
            stop = entry * (D("1") - D(pending_side) * config.stop_loss_pct / D("100"))
            stop_exit_fill = _adverse_fill(stop, pending_side, entry=False, adverse_bps=adverse_bps)
            stop_loss_per_unit = abs(entry - stop_exit_fill)
            round_trip_fee_per_unit = (entry + stop_exit_fill) * config.fee_bps_per_side / BPS
            risk_per_unit = stop_loss_per_unit + round_trip_fee_per_unit
            qty_by_risk = risk_cash / risk_per_unit
            qty_by_leverage = cash * config.max_leverage / entry
            raw_qty = min(qty_by_risk, qty_by_leverage)
            qty = raw_qty
            contract_qty = raw_qty
            rules = config.contract_rules
            multiplier = D("1")
            if rules is not None:
                multiplier = rules.contract_multiplier
                # Convert to contract units, round down to exchange precision,
                # then enforce underlying LOT_SIZE step. Iterate to a stable
                # quantity satisfying both independent exchange increments.
                contract_qty = (raw_qty / multiplier / rules.contract_qty_precision).to_integral_value(rounding=ROUND_DOWN) * rules.contract_qty_precision
                for _ in range(10):
                    underlying_qty = contract_qty * multiplier
                    underlying_qty = (underlying_qty / rules.underlying_step_size).to_integral_value(rounding=ROUND_DOWN) * rules.underlying_step_size
                    next_contract_qty = (underlying_qty / multiplier / rules.contract_qty_precision).to_integral_value(rounding=ROUND_DOWN) * rules.contract_qty_precision
                    if next_contract_qty == contract_qty:
                        break
                    contract_qty = next_contract_qty
                qty = contract_qty * multiplier
                if qty < raw_qty:
                    quantity_rounded += 1
                if (qty <= 0 or qty < rules.min_underlying_qty
                        or qty * entry < rules.min_notional_usdt
                        or (rules.max_underlying_qty is not None and qty > rules.max_underlying_qty)
                        or (qty % rules.underlying_step_size) != 0
                        or (contract_qty % rules.contract_qty_precision) != 0):
                    exchange_rejected += 1
                    qty = D("0")
            if qty > 0 and cash > 0:
                if qty_by_risk > qty_by_leverage:
                    exposure_limited += 1
                notional = qty * entry
                entry_fee = notional * config.fee_bps_per_side / BPS
                target = entry * (D("1") + D(pending_side) * config.take_profit_pct / D("100"))
                cash -= entry_fee
                position = _Position(pending_side, i, candle.open_time_ms, entry, qty,
                                     notional, stop, target, entry_fee, risk_cash,
                                     notional / cash, D("0"), contract_qty, multiplier)
            pending_side = None

        # Funding is charged only at exact bar-open funding timestamps while
        # a position was already open before that timestamp.
        while funding_index < len(funding) and funding[funding_index].timestamp_ms <= candle.open_time_ms:
            event = funding[funding_index]
            if position is not None and event.timestamp_ms > position.entry_time_ms:
                payment = D(position.side) * position.quantity * event.mark_price * event.rate
                position.funding_payment += payment
                cash -= payment
            funding_index += 1

        exit_reason = None
        raw_exit = None
        if position is not None:
            p = position
            if p.side == 1:
                stop_hit, target_hit = candle.low <= p.stop_price, candle.high >= p.target_price
                if stop_hit:
                    exit_reason = "stop_loss_same_bar_conservative" if target_hit else "stop_loss"
                    raw_exit = candle.open if candle.open <= p.stop_price else p.stop_price
                elif target_hit:
                    exit_reason = "take_profit_gap" if candle.open >= p.target_price else "take_profit"
                    raw_exit = candle.open if candle.open >= p.target_price else p.target_price
            else:
                stop_hit, target_hit = candle.high >= p.stop_price, candle.low <= p.target_price
                if stop_hit:
                    exit_reason = "stop_loss_same_bar_conservative" if target_hit else "stop_loss"
                    raw_exit = candle.open if candle.open >= p.stop_price else p.stop_price
                elif target_hit:
                    exit_reason = "take_profit_gap" if candle.open <= p.target_price else "take_profit"
                    raw_exit = candle.open if candle.open <= p.target_price else p.target_price

        if position is not None and exit_reason is not None and raw_exit is not None:
            p = position
            exit_price = _adverse_fill(raw_exit, p.side, entry=False, adverse_bps=adverse_bps)
            gross = D(p.side) * (exit_price - p.entry_price) * p.quantity
            exit_fee = exit_price * p.quantity * config.fee_bps_per_side / BPS
            net = gross - p.entry_fee - exit_fee - p.funding_payment
            cash += gross - exit_fee
            trade = BacktestTrade(
                symbol=symbol, side="long" if p.side == 1 else "short",
                entry_time_ms=p.entry_time_ms, exit_time_ms=candle.open_time_ms + 900_000,
                entry_price=p.entry_price, exit_price=exit_price, quantity=p.quantity,
                notional=p.notional, leverage_at_entry=p.leverage_at_entry,
                gross_pnl=gross, entry_fee=p.entry_fee,
                exit_fee=exit_fee, funding_payment=p.funding_payment, net_pnl=net,
                return_on_initial_risk_pct=(net / p.risk_cash * D("100")) if p.risk_cash else D("0"),
                exit_reason=exit_reason, holding_bars=i - p.entry_index + 1,
                contract_quantity=p.contract_quantity, contract_multiplier=p.contract_multiplier,
            )
            trades.append(trade)
            decision_index = p.entry_index - 1
            fold_index = min((fid for fid, start, end in fold_ranges if start <= decision_index < end), default=0)
            fold_trades.setdefault(fold_index, []).append(trade)
            position = None

        # Mark-to-market equity at candle close; cash already reflects fees/funding.
        unrealized = D("0")
        if position is not None:
            unrealized = D(position.side) * (candle.close - position.entry_price) * position.quantity
        equity_curve.append((candle.open_time_ms + 900_000, cash + unrealized))

        # Close any remaining position at the final available close, never carry
        # an unpriced position beyond the historical sample.
        if i == len(data) - 1 and position is not None:
            p = position
            exit_price = _adverse_fill(candle.close, p.side, entry=False, adverse_bps=adverse_bps)
            gross = D(p.side) * (exit_price - p.entry_price) * p.quantity
            exit_fee = exit_price * p.quantity * config.fee_bps_per_side / BPS
            net = gross - p.entry_fee - exit_fee - p.funding_payment
            cash += gross - exit_fee
            trade = BacktestTrade(
                symbol=symbol, side="long" if p.side == 1 else "short",
                entry_time_ms=p.entry_time_ms, exit_time_ms=candle.open_time_ms + 900_000,
                entry_price=p.entry_price, exit_price=exit_price, quantity=p.quantity,
                notional=p.notional, leverage_at_entry=p.leverage_at_entry,
                gross_pnl=gross, entry_fee=p.entry_fee,
                exit_fee=exit_fee, funding_payment=p.funding_payment, net_pnl=net,
                return_on_initial_risk_pct=(net / p.risk_cash * D("100")) if p.risk_cash else D("0"),
                exit_reason="end_of_data", holding_bars=i - p.entry_index + 1,
                contract_quantity=p.contract_quantity, contract_multiplier=p.contract_multiplier,
            )
            trades.append(trade)
            decision_index = p.entry_index - 1
            fold_index = min((fid for fid, start, end in fold_ranges if start <= decision_index < end), default=0)
            fold_trades.setdefault(fold_index, []).append(trade)
            position = None
            equity_curve[-1] = (candle.open_time_ms + 900_000, cash)

        # Decision is made only after current candle closes and can enter next bar.
        if position is None and i < len(data) - 1:
            record = records[i]
            if record.gate.phase == "CANDIDATE" and record.fusion.score != 0:
                pending_side = 1 if record.fusion.score > 0 else -1

    metrics = _metrics(trades, len(data) - config.warmup_bars - 1,
                       equity_curve, config.initial_equity, exposure_limited,
                       exchange_rejected, quantity_rounded)
    folds = []
    for fid, start, end in fold_ranges:
        ft = fold_trades.get(fid, [])
        wins = sum(1 for t in ft if t.net_pnl > 0)
        folds.append(BacktestFold(
            fold_index=fid, first_test_time_ms=data[start].open_time_ms,
            last_test_time_ms=data[end - 1].open_time_ms,
            observations=end - start, trades=len(ft), net_pnl=sum((t.net_pnl for t in ft), D("0")),
            win_rate_pct=D(wins) / D(len(ft)) * D("100") if ft else None,
        ))
    positive_fold_ratio = (D(sum(1 for fold in folds if fold.net_pnl > 0)) / D(len(folds))) if folds else D("0")
    validation_reasons = []
    if metrics.trades < 30:
        validation_reasons.append("insufficient_trade_sample")
    if "partial" in source_classification or "unverified" in source_classification:
        validation_reasons.append("market_history_not_complete_or_source_unverified")
    if metrics.net_pnl <= 0:
        validation_reasons.append("net_pnl_not_positive")
    if metrics.profit_factor is None or metrics.profit_factor < D("1.1"):
        validation_reasons.append("profit_factor_below_1_1")
    if metrics.max_drawdown_pct > D("20"):
        validation_reasons.append("max_drawdown_above_20_pct")
    if positive_fold_ratio < D("0.6"):
        validation_reasons.append("less_than_60_pct_positive_folds")
    validation = ValidationAssessment(
        status="RESEARCH_PASS_NOT_LIVE" if not validation_reasons else "REJECTED_OR_INSUFFICIENT",
        positive_fold_ratio=positive_fold_ratio,
        reason_codes=tuple(validation_reasons) if validation_reasons else ("research_thresholds_met_not_live_authorization",),
    )
    return BacktestReport(
        symbol=symbol, interval=interval, source_classification=source_classification,
        execution_model="next-bar-open; adverse spread/slippage; per-side fee; OHLC stop/target with stop-first ambiguity; optional timestamped funding; current contract multiplier/LOT_SIZE/minNotional precision when supplied",
        config=config, metrics=metrics, validation=validation, trades=tuple(trades), folds=tuple(folds),
        equity_curve=tuple(equity_curve),
        data_limitations=(
            "OHLCV prices are historical observations, not exchange-confirmed fills.",
            "Spread, slippage and fees are caller-supplied assumptions unless independently sourced.",
            "Funding is included only when timestamped funding events with mark prices are supplied; absent funding is not zero-cost evidence.",
            "OHLC bars cannot reveal intrabar path; if stop and target both touch, stop is assumed first.",
            "Current contract quantity precision, LOT_SIZE, minNotional and contract multiplier are modeled only when current contract rules are supplied; historical rule changes are not reconstructed.",
            "No liquidation engine, maintenance-margin tier transitions, partial fills, order-book queue, latency, or mark-price-triggered stop execution is modeled.",
            "One open position per symbol; no cross-symbol portfolio correlation or shared-margin simulation.",
            "Signals use only closed candles; execution begins no earlier than the next candle open.",
        ),
    )
