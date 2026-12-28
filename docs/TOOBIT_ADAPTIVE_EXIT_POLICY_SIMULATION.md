# Toobit Adaptive Exit-Policy Simulation

## Scope and isolation

This is a research-only simulation on an isolated branch based on the prior diagnostics work. It reads the already-reviewed rolling 30-day TRX/XAU 15m OHLCV window and Toobit's public settled funding history. It does not write to Supabase, access private account endpoints, submit orders, change production settings, promote a model, or modify the prospective seven-day holdout collector or lockbox.

## Compared policies

All policies use the same candidate signal cohort, next-15m-candle-open entry proxy, and maximum eight-candle holding period:

- \`fixed_8bar\`: baseline exit at the eighth candle close.
- \`atr_stop_1_5\`: initial stop 1.5 times the 14-bar ATR; otherwise exit at the time limit.
- \`atr_bracket_1_0x1_5\`: stop at 1.0 ATR and take profit at 1.5 ATR.
- \`staged_50pct_1r_trailing\`: realize half at +1 ATR, move the remaining stop to breakeven on the next candle, then trail by 1 ATR from the favorable extreme.

ATR uses only completed candles through the signal candle close. Signals without a full 14-bar ATR warm-up are excluded.

## Conservative OHLC execution assumptions

If stop and target are both touched within one candle, stop is assumed to execute first. A trailing stop is updated only after a candle closes and is active from the next candle, preventing same-bar look-ahead. Entries and exits are OHLC proxies, not actual fills. Staged partial exits are accounted for as weighted returns on initial notional.

## Costs

The simulation reports three public VIP0 fee assumptions: maker/maker 4 bps, maker/taker 10 bps, and taker/taker 16 bps round trip. Adverse settled funding is included; funding credits are excluded. For conservative staged-exit accounting, adverse funding is charged on full initial notional throughout the modeled holding interval, even after a partial exit. Fees and funding are not account-verified. Slippage is not measured and is excluded.

## Interpretation limits

This is per-signal analysis, not a portfolio simulation: signals may overlap and no capital allocation, compounding, concurrent exposure, liquidation, spread, queue position, latency, market impact or actual fill probability is modeled. It does not establish a production-optimal exit policy. The 30-day history has already been reviewed and is not an untouched holdout. No thresholds should be promoted based on this report alone; any candidate must be frozen and evaluated prospectively on a separate untouched sample.
