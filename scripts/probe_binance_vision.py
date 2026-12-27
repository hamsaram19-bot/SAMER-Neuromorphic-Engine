#!/usr/bin/env python3
"""Small access probe for the official Binance Vision USD-M daily kline archive."""
from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from samer.market.binance_vision_archive import ASSETS if False else SYMBOLS, fetch_daily_klines

today = datetime.now(timezone.utc).date()
old_day = today - timedelta(days=180)
recent_day = today - timedelta(days=2)
result = {"source":"data.binance.vision USD-M daily 15m archives","probes":{}}
for asset in ("BTC","ETH","SOL","TRX","XAU"):
    result["probes"][asset] = {}
    for label, day in (("oldest_window",old_day),("recent_window",recent_day)):
        item = fetch_daily_klines(asset, day)
        result["probes"][asset][label] = {
            "date":day.isoformat(),
            "status":item["status"],
            "rows":len(item.get("rows",[])),
            "symbol":SYMBOLS[asset],
            "archive_sha256":item.get("archive_sha256"),
        }
print(json.dumps(result,indent=2,sort_keys=True))
