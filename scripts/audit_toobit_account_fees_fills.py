#!/usr/bin/env python3
"""Read-only account-specific Toobit fee/fill audit for TRX and XAU."""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from samer.exchange.toobit_account_audit import ToobitAccountAuditClient

ASSETS = ("TRX", "XAU")
WINDOW_MS = 30 * 24 * 60 * 60 * 1000
MAX_FILLS = 1000


def dec(value, field: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"invalid numeric field: {field}") from None
    if not result.is_finite():
        raise ValueError(f"non-finite numeric field: {field}")
    return result


def summarize_fills(rows: list[dict], contract_multiplier: Decimal) -> dict:
    maker_count = taker_count = 0
    maker_notional = taker_notional = Decimal("0")
    commission_usdt = rebate_usdt = realized_pnl = Decimal("0")
    non_usdt_fee_fills = 0
    total_notional = Decimal("0")
    long_count = short_count = unknown_direction_count = 0

    for row in rows:
        price = dec(row.get("price"), "price")
        qty = dec(row.get("qty"), "qty")
        if price < 0 or qty < 0:
            raise ValueError("negative fill price or quantity")
        notional = price * qty * contract_multiplier
        total_notional += notional
        is_maker = row.get("isMaker")
        if is_maker is True:
            maker_count += 1
            maker_notional += notional
        elif is_maker is False:
            taker_count += 1
            taker_notional += notional
        else:
            raise ValueError("fill is missing boolean isMaker field")

        if row.get("commissionAsset") == "USDT":
            commission_usdt += dec(row.get("commission", "0"), "commission")
            rebate_usdt += dec(row.get("makerRebate", "0"), "makerRebate")
        else:
            non_usdt_fee_fills += 1
        realized_pnl += dec(row.get("realizedPnl", "0"), "realizedPnl")

        side = row.get("positionSide")
        if side == "LONG":
            long_count += 1
        elif side == "SHORT":
            short_count += 1
        else:
            unknown_direction_count += 1

    def bps(amount: Decimal, base: Decimal) -> str | None:
        return str(amount / base * Decimal("10000")) if base > 0 else None

    return {
        "fill_count": len(rows),
        "maker_fill_count": maker_count,
        "taker_fill_count": taker_count,
        "long_fill_count": long_count,
        "short_fill_count": short_count,
        "unknown_direction_fill_count": unknown_direction_count,
        "gross_traded_notional_usdt": str(total_notional),
        "maker_traded_notional_usdt": str(maker_notional),
        "taker_traded_notional_usdt": str(taker_notional),
        "commission_usdt": str(commission_usdt),
        "maker_rebate_usdt": str(rebate_usdt),
        "realized_pnl_usdt": str(realized_pnl),
        "non_usdt_commission_fill_count": non_usdt_fee_fills,
        "effective_commission_bps_all_fills": bps(commission_usdt, total_notional),
        "effective_commission_bps_maker_fills": bps(
            sum((dec(r.get("commission", "0"), "commission") for r in rows
                 if r.get("isMaker") is True and r.get("commissionAsset") == "USDT"), Decimal("0")),
            maker_notional,
        ),
        "effective_commission_bps_taker_fills": bps(
            sum((dec(r.get("commission", "0"), "commission") for r in rows
                 if r.get("isMaker") is False and r.get("commissionAsset") == "USDT"), Decimal("0")),
            taker_notional,
        ),
        "fill_ids_or_account_ids_exposed": False,
    }


def rate_to_bps(value: str) -> str:
    return str(dec(value, "commission rate") * Decimal("10000"))


def main() -> int:
    api_key = os.environ.get("TOOBIT_API_KEY", "").strip()
    api_secret = os.environ.get("TOOBIT_API_SECRET", "").strip()
    if not api_key or not api_secret:
        raise SystemExit(
            "Missing TOOBIT_API_KEY / TOOBIT_API_SECRET. "
            "Provide existing credentials through the secret manager; never paste them into chat."
        )

    client = ToobitAccountAuditClient(api_key=api_key, api_secret=api_secret, timeout=20)
    server_time_ms = client.server_time()
    start_time_ms = server_time_ms - WINDOW_MS
    contracts = client.eligible_contracts()
    report = {
        "status": "passed",
        "mode": "read_only_toobit_account_fee_fill_audit",
        "window_start_utc": datetime.fromtimestamp(start_time_ms / 1000, tz=timezone.utc).isoformat(),
        "window_end_utc": datetime.fromtimestamp(server_time_ms / 1000, tz=timezone.utc).isoformat(),
        "window_days": 30,
        "assets": {},
        "orders_submitted": False,
        "account_settings_changed": False,
        "database_modified": False,
        "secrets_or_raw_fill_ids_printed": False,
    }

    for asset in ASSETS:
        try:
            contract = contracts.get(asset)
            if not isinstance(contract, dict) or not contract.get("symbol"):
                raise ValueError("active linear USDT-M contract not found")
            symbol = contract["symbol"]
            multiplier = dec(contract.get("contractMultiplier"), "contractMultiplier")
            if multiplier <= 0:
                raise ValueError("invalid contract multiplier")

            rates = client.commission_rate(symbol)
            fills = client.user_trades(
                symbol, start_time=start_time_ms, end_time=server_time_ms, limit=MAX_FILLS
            )
            report["assets"][asset] = {
                "status": "passed",
                "symbol": symbol,
                "account_commission_rates": rates,
                "account_commission_rates_bps": {
                    key: rate_to_bps(value) for key, value in rates.items()
                },
                "fills": summarize_fills(fills, multiplier),
                "fill_window_may_be_truncated": len(fills) == MAX_FILLS,
                "pagination_note": (
                    "API returned the 1000-row limit; additional fills may exist and must be fetched by ID cursor."
                    if len(fills) == MAX_FILLS else
                    "Response was below the per-request limit; confirm account history retention in Toobit."
                ),
            }
        except Exception as exc:
            report["status"] = "partial"
            report["assets"][asset] = {
                "status": "failed",
                "error_type": type(exc).__name__,
                "message": str(exc)[:200],
                "raw_response_printed": False,
            }

    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if all(v.get("status") == "passed" for v in report["assets"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
