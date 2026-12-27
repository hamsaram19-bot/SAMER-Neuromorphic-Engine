#!/usr/bin/env python3
"""Snapshot public Toobit linear-contract sizing filters for reproducible research."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from samer.exchange.toobit import ToobitReadOnlyClient

ASSETS = ("BTC", "ETH", "SOL", "TRX", "XAU")


def main() -> int:
    client = ToobitReadOnlyClient(timeout=15)
    server_time = client.server_time()
    contracts = client.eligible_contracts()
    output = {"schema_version": 1, "source": "toobit_public_exchangeInfo",
              "retrieved_at_ms": server_time, "contracts": {}}
    failures = []
    for asset in ASSETS:
        contract = contracts.get(asset)
        if not contract:
            failures.append(asset + ":missing_active_contract")
            continue
        filters = {item.get("filterType"): item for item in contract.get("filters", [])
                   if isinstance(item, dict)}
        lot = filters.get("LOT_SIZE")
        if not isinstance(lot, dict):
            failures.append(asset + ":missing_LOT_SIZE")
            continue
        try:
            multiplier = str(contract["contractMultiplier"])
            min_qty = str(lot["minQty"])
            step = str(lot["stepSize"])
            precision = str(contract["minTradePrecision"])
            max_qty = str(lot["maxQty"]) if lot.get("maxQty") is not None else None
            reported_min_notional = str(filters.get("MIN_NOTIONAL", {}).get("minNotional", "0"))
        except (KeyError, TypeError):
            failures.append(asset + ":incomplete_contract_filters")
            continue
        output["contracts"][asset] = {
            "symbol": contract["symbol"],
            "contract_multiplier": multiplier,
            "min_underlying_qty": min_qty,
            "underlying_step_size": step,
            "contract_qty_precision": precision,
            "max_underlying_qty": max_qty,
            "reported_min_notional_value_quantity_only": reported_min_notional,
            "min_notional_enforced_for_quantity_orders": "0",
            "risk_limits": contract.get("riskLimits", []),
            "status": contract.get("status"),
            "inverse": contract.get("inverse"),
            "quote_asset": contract.get("quoteAsset"),
        }
    if failures:
        output["collection_warnings"] = failures
    payload = (json.dumps(output, sort_keys=True, indent=2) + "\n").encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()
    Path("artifacts").mkdir(exist_ok=True)
    Path("artifacts/toobit_contract_specs.json").write_bytes(payload)
    Path("artifacts/toobit_contract_specs.json.sha256").write_text(digest + "\n", encoding="ascii")
    print(json.dumps({"status": "completed" if not failures else "partial",
                      "sha256": digest, "contract_count": len(output["contracts"]),
                      "warnings": failures, "credentials_used": False}, indent=2))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
