# TRX / XAU Direction and Trade-Excursion Diagnostics

## Status and isolation

This is a read-only research extension on a branch separate from `main`. It does
not edit the prospective 7-day holdout manifest, collector, workflow, lockbox
tables, frozen configuration, or frozen commit. It uses only the existing
rolling Toobit 30-day OHLCV history, which has already been inspected and is
not an untouched holdout.

Run locally/through an explicitly dispatched research job with
`python scripts/diagnose_toobit_trade_excursions.py`. Required environment
variables are `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`; the script
performs SELECT-only reads. It checks active Toobit contract metadata, exact
2,880-candle coverage, interval continuity, and freshness before evaluating
TRX and XAU. It never writes to Supabase or calls private exchange endpoints.

## Predeclared analysis

- **Direction:** LONG and SHORT are scored separately from the sign of the
  existing fused shadow score. No score, gate, or production rule is changed.
- **Entry timing:** signal is observed at candle close. Early entry is modeled
  at the next candle open; late entry is modeled one additional 15-minute
  candle later. This is a fixed one-bar delay comparison.
- **Holding period:** evaluate exits after 1, 2, 4, and 8 15-minute candles
  from entry, using the same signal cohort wherever future data is available.
- **MAE / MFE:** calculate maximum adverse and favorable excursions from the
  entry open to the low/high range across the holding window, directionally
  adjusted for LONG or SHORT.
- **Trend strength:** bucket the absolute return of the signal candle as weak
  (<8 bps), moderate (8 to <20 bps), or strong (>=20 bps).
- **Volume:** compare signal-candle volume with the mean of the preceding 20
  complete candles only; buckets are below average, 1.0x to <1.2x, and >=1.2x.
  If a 20-candle prior baseline is unavailable or zero, report unknown.
- **Costs:** report assumed round-trip costs of 2 and 5 bps separately.

Every dimension reports observation count, win rate after assumed cost, average
and total net bps, and average MAE/MFE. Coverage reports how many signals are
omitted because the requested future horizon is unavailable.

## Interpretation and limitations

This is a per-signal diagnostic, not a portfolio backtest. Signals may overlap.
The next-open entry is a modeling convention, not a confirmed fill. OHLC does
not reveal the order of intrabar highs and lows, so MAE/MFE are range extrema,
not a simulated stop/limit execution path. Funding, spread, real fees, slippage,
market impact, latency, liquidation and portfolio exposure are not modeled.
Trend buckets are descriptive groupings, not calibrated probabilities.

No subgroup or holding period is promoted automatically. Small samples must be
treated as inconclusive. The historical data has already been reviewed and
cannot replace the separately locked prospective holdout. The report has no
execution effect: no orders, database changes, model training, model promotion,
or production-setting changes.
