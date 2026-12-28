# Prospective Shadow Holdout Protocol

## Locked design

The confirmatory holdout is a separate append-only dataset for TRX and XAU, 15-minute candles, with 672 contiguous candles (7 full days) required for each asset. It is not read from or written into the rolling `toobit_ohlcv` table.

The first successful manual collector run creates a one-row manifest containing the exact GitHub commit SHA, SHA-256 of the frozen holdout config, UTC start time, and first eligible candle open time. The first eligible candle opens at the next 15-minute boundary after the manifest is created, so no candle already in progress at freeze time is included. Later collector runs must use exactly the same commit and config hash. A code/config change causes collection to stop rather than silently mixing versions.

## Integrity controls

- Dedicated Supabase tables, separate from the rolling 30-day dataset.
- Primary key `(asset, interval, open_time_ms)`.
- RLS enabled; access restricted to service_role.
- Database triggers reject UPDATE and DELETE on both manifest and candle records.
- Collector uses INSERT with duplicate-ignore only; no upsert/update.
- Missing candles, gaps, stale data, changed commit, or changed config are reported as failures; no synthetic candles.
- No evaluator reads the holdout while it is accumulating. Evaluation is enabled only after both assets have 672 contiguous candles and the collection period is complete.

## Frozen evaluation policy

- Assets: TRX and XAU only.
- Interval: 15m.
- Minimum: 672 contiguous completed candles per asset.
- Frozen score thresholds: 0.25, 0.65, 0.70, 0.80, 0.90, 1.00.
- Confidence floor: 0.50.
- Volume surge ratio: 1.20.
- Warmup: 32 bars; walk-forward test window: 96 bars.
- Cost sensitivity: 2 and 5 bps (assumptions, not verified exchange costs).
- Metrics: candidate count/rate, post-cost win rate, total/average net bps, max drawdown, positive fold count/ratio, median fold net.
- One evaluation only, after completion. No parameter tuning or asset selection while accruing.

The exact code SHA, config hash, UTC start/end and candle boundaries are recorded in the manifest/evaluation artifact. If the code or config changes, this holdout is invalidated and must not be used as confirmatory evidence.

## Scope

Research-only. No Toobit private credentials, orders, trade execution, model training, model promotion, or modifications to the rolling OHLCV table.
