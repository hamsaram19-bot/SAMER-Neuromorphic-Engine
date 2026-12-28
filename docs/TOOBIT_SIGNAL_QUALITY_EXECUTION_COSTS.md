# Toobit Signal Quality and Execution-Cost Diagnostics

## Safety and data isolation

This is a read-only research extension on a branch stacked on the historical excursion diagnostics PR. It does not modify `main`, the prospective 7-day holdout manifest/collector/lockbox, model weights, production settings, or execution permissions. It reads the existing reviewed 30-day Toobit OHLCV history from Supabase and public Toobit funding history. No private API credentials or account endpoints are used.

## Signal quality

Only replay records marked `CANDIDATE` are evaluated. The signed fusion score defines LONG/SHORT direction; absolute score strength is grouped into 0.25–0.40, 0.40–0.60, 0.60–0.80 and 0.80–1.00 buckets. These are descriptive score bands, not calibrated probabilities. Each bucket reports counts and returns by direction and holding horizon.

## Published Toobit fee assumptions

The public Toobit Futures fee schedule lists VIP0 maker 0.0200% and taker 0.0800% per filled side. The diagnostic therefore evaluates:
- maker open + maker close: 4 bps round trip;
- maker open + taker close: 10 bps round trip;
- taker open + taker close: 16 bps round trip.

It also reports the published VIP0–VIP7 fee-tier sensitivity. The user's current VIP tier and personal commission rate are not known; these are public schedule assumptions, not account-specific fee verification. Fees are applied to modeled entry and exit notional, with no leverage multiplier.

## Funding

The script reads public settled Toobit funding history for the exact active contract. Funding is attributed only when a settlement timestamp falls strictly inside the modeled holding interval. Positive rates are a cost to LONG and a credit to SHORT; negative rates reverse this. Records at exact entry/exit boundaries are excluded because OHLCV cannot establish event ordering. Special-dividend settlements are retained and separately counted.

## Slippage and execution realism

Historical order-book snapshots, queue position, fill type, latency, market impact and actual account fills are not present in the OHLCV dataset. Slippage is therefore not fabricated or included in net results. The report shows net performance after published fee scenarios and settled funding but before slippage, plus the remaining average round-trip slippage budget before breakeven. Actual per-account commission and realized slippage require authenticated account fill data and must be audited separately.

## Limitations

Signals may overlap; this is per-signal attribution, not portfolio PnL. Entry at the next candle open is a proxy, not an exchange fill. The rolling 30-day history has already been reviewed and is not the locked prospective holdout. No orders, database writes, model training/promotion, or production setting changes occur.
