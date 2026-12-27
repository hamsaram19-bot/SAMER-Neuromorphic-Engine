#!/usr/bin/env python3
"""Run the historical backtest/validation engine on accepted research data."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import asdict, replace
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from samer.backtest.engine import BacktestConfig, ContractRules, FundingEvent, run_historical_backtest
from samer.market.binance_dataset import load_binance_15m_dataset
from samer.market.toobit_dataset import load_toobit_15m_dataset

ASSETS = ("BTC", "ETH", "SOL", "TRX", "XAU")


def encode(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, tuple):
        return [encode(item) for item in value]
    if isinstance(value, dict):
        return {key: encode(item) for key, item in value.items()}
    if hasattr(value, "__dataclass_fields__"):
        return encode(asdict(value))
    return value


def load_funding_jsonl(path: Path, expected_symbol: str) -> tuple[FundingEvent, ...]:
    manifest_path = Path(str(path) + ".manifest.json")
    try:
        raw = path.read_bytes()
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise ValueError("funding JSONL and its .manifest.json are both required") from None
    if hashlib.sha256(raw).hexdigest() != manifest.get("sha256"):
        raise ValueError("funding dataset SHA-256 mismatch")
    if manifest.get("source") not in {"toobit_public_historyFundingRate_plus_markPrice_klines", "toobit_funding_history", "binance_funding_history"}:
        raise ValueError("funding source must be explicitly identified as exchange history")
    if manifest.get("symbol") != expected_symbol:
        raise ValueError("funding manifest symbol does not match candle symbol")
    events = []
    for line in raw.decode("utf-8").splitlines():
        row = json.loads(line)
        if row.get("symbol") != expected_symbol:
            raise ValueError("funding row symbol mismatch")
        events.append(FundingEvent(
            symbol=expected_symbol,
            timestamp_ms=int(row["timestamp_ms"]),
            rate=Decimal(str(row["rate"])),
            mark_price=Decimal(str(row["mark_price"])),
        ))
    if manifest.get("record_count") != len(events):
        raise ValueError("funding manifest record count mismatch")
    return tuple(events)


def load_contract_rules(path: Path, asset: str, expected_symbol: str) -> ContractRules:
    try:
        raw = path.read_bytes()
        expected_hash = Path(str(path) + ".sha256").read_text(encoding="ascii").strip()
        snapshot = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("contract-spec snapshot and SHA-256 sidecar are required") from None
    if hashlib.sha256(raw).hexdigest() != expected_hash:
        raise ValueError("contract-spec snapshot SHA-256 mismatch")
    if snapshot.get("source") != "toobit_public_exchangeInfo":
        raise ValueError("contract specs must originate from Toobit public exchangeInfo")
    item = snapshot.get("contracts", {}).get(asset)
    if not isinstance(item, dict) or item.get("symbol") != expected_symbol:
        raise ValueError("contract spec missing or symbol mismatch for " + asset)
    if item.get("inverse") is not False or item.get("quote_asset") != "USDT" or item.get("status") != "TRADING":
        raise ValueError("contract spec is not an active linear USDT-M contract")
    max_qty = item.get("max_underlying_qty")
    return ContractRules(
        contract_multiplier=Decimal(str(item["contract_multiplier"])),
        min_underlying_qty=Decimal(str(item["min_underlying_qty"])),
        underlying_step_size=Decimal(str(item["underlying_step_size"])),
        contract_qty_precision=Decimal(str(item["contract_qty_precision"])),
        # Toobit documents MIN_NOTIONAL for valueQuantity submissions only.
        # This simulator sizes quantity orders, so it is recorded but not enforced.
        min_notional_usdt=Decimal(str(item.get("min_notional_enforced_for_quantity_orders", "0"))),
        max_underlying_qty=Decimal(str(max_qty)) if max_qty is not None else None,
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--venue", choices=("binance", "toobit"), default="binance")
    parser.add_argument("--data-dir", type=Path, default=Path("artifacts/binance_vision_historical"))
    parser.add_argument("--allow-partial-toobit", action="store_true", help="explicitly permit a contiguous partial Toobit range")
    parser.add_argument("--funding-dir", type=Path, default=None, help="directory with per-asset JSONL and SHA-256 funding manifests")
    parser.add_argument("--contract-specs", type=Path, default=None, help="Toobit exchangeInfo contract filter snapshot with SHA-256 sidecar")
    parser.add_argument("--output", type=Path, default=Path("artifacts/historical_backtest"))
    parser.add_argument("--assets", default=",".join(ASSETS))
    parser.add_argument("--initial-equity", type=Decimal, default=Decimal("10000"))
    parser.add_argument("--risk-per-trade-pct", type=Decimal, default=Decimal("0.5"))
    parser.add_argument("--max-leverage", type=Decimal, default=Decimal("3"))
    parser.add_argument("--stop-loss-pct", type=Decimal, default=Decimal("0.5"))
    parser.add_argument("--take-profit-pct", type=Decimal, default=Decimal("1"))
    parser.add_argument("--fee-bps-per-side", type=Decimal, default=Decimal("2"))
    parser.add_argument("--spread-bps-per-side", type=Decimal, default=Decimal("1"))
    parser.add_argument("--slippage-bps-per-side", type=Decimal, default=Decimal("1"))
    parser.add_argument("--warmup-bars", type=int, default=96)
    parser.add_argument("--test-window-bars", type=int, default=672)
    args = parser.parse_args()
    assets = tuple(item.strip().upper() for item in args.assets.split(",") if item.strip())
    if not assets or len(set(assets)) != len(assets) or any(a not in ASSETS for a in assets):
        parser.error("assets must be a unique comma-separated subset of " + ",".join(ASSETS))
    args.output.mkdir(parents=True, exist_ok=True)

    results = {
        "engine": "SAMER_HISTORICAL_BACKTEST_VALIDATION_V1",
        "source": "BINANCE_VISION_OFFICIAL_PUBLIC_DATA" if args.venue == "binance" else "TOOBIT_PUBLIC_USDTM_MARKET_DATA",
        "venue": args.venue.upper(),
        "market": "USDT-M Futures" if args.venue == "toobit" else "USD-M Futures",
        "signal": "existing causal candle replay; shadow candidate score direction",
        "execution": "next 15m candle open; configured spread/slippage/fees; stop-first same-bar ambiguity",
        "live_trading_enabled": False,
        "assets": {},
    }
    for asset in assets:
        if args.venue == "binance":
            candles = load_binance_15m_dataset(args.data_dir, asset)
            source_classification = "binance_vision_official_public_ohlcv_research"
        else:
            candles = load_toobit_15m_dataset(
                args.data_dir, asset, require_complete=not args.allow_partial_toobit,
            )
            source_classification = (
                "toobit_public_usdtm_ohlcv_partial_range"
                if args.allow_partial_toobit else "toobit_public_usdtm_ohlcv_complete"
            )
        funding_events = ()
        funding_status = "not_supplied_funding_not_modeled"
        if args.funding_dir is not None:
            funding_path = args.funding_dir / f"{asset.lower()}_funding.jsonl"
            funding_events = load_funding_jsonl(funding_path, candles[0].symbol)
            funding_status = "included_hash_verified_exchange_funding_and_mark_price"
        contract_rules = None
        contract_rules_status = "not_supplied_exchange_quantity_filters_not_modeled"
        if args.venue == "toobit" and args.contract_specs is not None:
            contract_rules = load_contract_rules(args.contract_specs, asset, candles[0].symbol)
            contract_rules_status = "included_hash_verified_current_toobit_contract_multiplier_and_quantity_filters"
        config = BacktestConfig(
            initial_equity=args.initial_equity,
            risk_per_trade_pct=args.risk_per_trade_pct,
            max_leverage=args.max_leverage,
            stop_loss_pct=args.stop_loss_pct,
            take_profit_pct=args.take_profit_pct,
            fee_bps_per_side=args.fee_bps_per_side,
            spread_bps_per_side=args.spread_bps_per_side,
            slippage_bps_per_side=args.slippage_bps_per_side,
            warmup_bars=args.warmup_bars,
            test_window_bars=args.test_window_bars,
            contract_rules=contract_rules,
        )
        report = run_historical_backtest(
            candles, config=config, funding_events=funding_events,
            source_classification=source_classification,
        )
        results["assets"][asset] = {
            "funding_data_status": funding_status,
            "contract_rules_status": contract_rules_status,
            "report": encode(report),
        }

    output = args.output / "historical-backtest-validation.json"
    output.write_text(json.dumps(results, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
