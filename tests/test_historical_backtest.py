from dataclasses import replace
from decimal import Decimal as D

import pytest

from samer.market.historical_data import HistoricalCandle
from samer.backtest.engine import (
    BacktestConfig, ContractRules, FundingEvent, run_historical_backtest,
)


def tape(prices=None):
    prices = prices or [D("100") + D(i) for i in range(40)]
    rows = []
    for i, close in enumerate(prices):
        op = close
        rows.append(HistoricalCandle(
            asset="BTC", symbol="BTCUSDT", interval="15m",
            open_time_ms=i * 900_000,
            open=op, high=max(op, close) + D("0.2"),
            low=min(op, close) - D("0.2"), close=close,
            volume=D("20") if i % 3 == 2 else D("10"),
        ))
    return tuple(rows)


def cfg(**kwargs):
    base = dict(
        initial_equity=D("10000"), risk_per_trade_pct=D("0.5"),
        max_leverage=D("3"), stop_loss_pct=D("0.5"),
        take_profit_pct=D("1"), fee_bps_per_side=D("0"),
        spread_bps_per_side=D("0"), slippage_bps_per_side=D("0"),
        warmup_bars=20, test_window_bars=8,
    )
    base.update(kwargs)
    return BacktestConfig(**base)


def test_runs_causal_backtest_and_reports_costs_and_equity():
    report = run_historical_backtest(tape(), config=cfg())
    assert report.symbol == "BTCUSDT"
    assert report.metrics.observations == 19
    assert report.metrics.trades > 0
    assert report.equity_curve
    assert report.metrics.net_pnl == sum((t.net_pnl for t in report.trades), D("0"))
    assert report.metrics.fees_paid == 0
    assert report.folds


def test_signal_at_close_enters_no_earlier_than_next_open():
    data = list(tape())
    data[21] = replace(data[21], open=D("130"), high=D("130.1"), low=D("129.9"), close=D("130"))
    report = run_historical_backtest(data, config=cfg())
    if report.trades:
        assert report.trades[0].entry_time_ms >= data[21].open_time_ms
        assert report.trades[0].entry_price == data[21].open


def test_same_bar_stop_and_target_uses_conservative_stop():
    data = list(tape())
    # Create an extreme range after a signal has had a chance to enter.
    data[22] = replace(data[22], high=D("150"), low=D("90"))
    report = run_historical_backtest(data, config=cfg())
    assert any(t.exit_reason == "stop_loss_same_bar_conservative" for t in report.trades)


def test_funding_payment_is_charged_at_aligned_event_while_position_open():
    data = tape()
    event = FundingEvent("BTCUSDT", 22 * 900_000, D("0.001"), D("122"))
    report = run_historical_backtest(
        data, config=cfg(), funding_events=(event,),
    )
    assert report.metrics.funding_paid != 0
    assert any(t.funding_payment != 0 for t in report.trades)


def test_risk_and_leverage_caps_are_enforced():
    report = run_historical_backtest(
        tape(), config=cfg(risk_per_trade_pct=D("5"), max_leverage=D("0.2")),
    )
    assert report.metrics.exposure_limited_entries > 0
    assert all(t.leverage_at_entry <= D("0.2") for t in report.trades)


def test_rejects_gaps_mixed_symbols_bad_costs_and_bad_funding():
    data = tape()
    with pytest.raises(ValueError, match="contiguous"):
        run_historical_backtest((data[0], replace(data[1], open_time_ms=1_800_000), *data[2:]), config=cfg())
    with pytest.raises(ValueError, match="exactly one asset"):
        run_historical_backtest((data[0], replace(data[1], symbol="ETHUSDT"), *data[2:]), config=cfg())
    with pytest.raises(ValueError, match="execution costs"):
        run_historical_backtest(data, config=cfg(fee_bps_per_side=D("-1")))
    with pytest.raises(ValueError, match="align"):
        run_historical_backtest(data, config=cfg(), funding_events=(
            FundingEvent("BTCUSDT", 123, D("0.01"), D("100")),
        ))


def test_regular_and_special_funding_records_at_same_settlement_are_both_applied():
    data = tape()
    events = (
        FundingEvent("BTCUSDT", 22 * 900_000, D("0.001"), D("122")),
        FundingEvent("BTCUSDT", 22 * 900_000, D("0.002"), D("122")),
    )
    report = run_historical_backtest(data, config=cfg(), funding_events=events)
    charged = [t for t in report.trades if t.funding_payment != 0]
    assert charged
    assert sum((t.funding_payment for t in charged), D("0")) == report.metrics.funding_paid


def test_partial_history_can_run_for_diagnostics_but_never_passes_validation():
    report = run_historical_backtest(
        tape(), config=cfg(),
        source_classification="toobit_public_usdtm_ohlcv_partial_range",
    )
    assert report.validation.status == "REJECTED_OR_INSUFFICIENT"
    assert "market_history_not_complete_or_source_unverified" in report.validation.reason_codes



def test_toobit_contract_multiplier_and_quantity_filters_are_applied():
    rules = ContractRules(
        contract_multiplier=D("0.001"),
        min_underlying_qty=D("0.0001"),
        underlying_step_size=D("0.0001"),
        contract_qty_precision=D("0.1"),
        min_notional_usdt=D("0"),
    )
    report = run_historical_backtest(tape(), config=cfg(contract_rules=rules))
    assert report.trades
    for trade in report.trades:
        assert trade.quantity == trade.contract_quantity * trade.contract_multiplier
        assert trade.quantity % rules.underlying_step_size == 0
        assert trade.contract_quantity % rules.contract_qty_precision == 0


def test_exchange_minimum_quantity_rejects_untradeable_entries():
    rules = ContractRules(
        contract_multiplier=D("0.001"),
        min_underlying_qty=D("1000"),
        underlying_step_size=D("0.0001"),
        contract_qty_precision=D("0.1"),
    )
    report = run_historical_backtest(tape(), config=cfg(contract_rules=rules))
    assert report.metrics.trades == 0
    assert report.metrics.exchange_rule_rejected_entries > 0


def test_contract_rules_reject_invalid_precision():
    rules = ContractRules(contract_multiplier=D("0"), contract_qty_precision=D("0"))
    with pytest.raises(ValueError, match="quantity increments"):
        run_historical_backtest(tape(), config=cfg(contract_rules=rules))
