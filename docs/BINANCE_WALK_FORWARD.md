# Binance OHLCV Walk-Forward Research

## Scope and separation

This evaluation consumes only the accepted six-month Binance Vision USDⓈ-M 15m archive. It does not use Toobit candles, order-book data, account data, or execution endpoints. It is a shadow-only historical research run; it cannot place orders or enable live trading.

## Data gate

Before evaluation, the loader checks:
- manifest source is `binance_vision_usdm_daily_klines`;
- exact allowlisted asset, symbol, and 15m interval match;
- manifest reports 100% coverage, zero missing candles, and no gaps;
- normalized JSONL SHA-256 matches the manifest;
- each row's asset, symbol, interval, OHLCV values, and timestamp pass strict validation;
- timestamps are strictly increasing and contiguous at 15-minute intervals;
- parsed candle count and time bounds match the manifest.

Any failed check aborts that asset rather than silently skipping or repairing data.

## Signal and evaluation method

The candle replay is a separate OHLCV path. It does not invent bid/ask prices, order-book depth, spread, or liquidity. The liquidity specialist consequently has zero confidence; the fusion uses the available trend and volatility channels. Volume is preserved and validated in the source dataset but is not yet a model feature.

At candle t close, the replay uses only that candle and earlier candles. The candidate is scored against the close-to-close return to candle t+1. The holding period is one 15-minute observation interval. Warmup is 96 bars; out-of-sample test windows are 672 bars (one week), with chronological expanding-prefix replay and no future rows entering feature state.

The runner reports four explicit round-trip cost sensitivity cases: 0, 5, 10, and 20 bps. These are scenario assumptions, not asserted exchange fee schedules. Each report includes candidate coverage, win rate, average gross/net bps, cumulative net bps, drawdown, folds, and regime-separated metrics.

## Limitations

- Binance historical prices are not Toobit prices or Toobit execution records.
- Close-to-close candle returns are not executable fills.
- No bid/ask spread, market impact, slippage, latency, funding, or actual commission is modeled.
- There is no portfolio aggregation, overlapping-position accounting, leverage, margin, stop-loss, take-profit, or position sizing simulation.
- The current specialist set does not use candle volume; it has no order-book/liquidity evidence.
- The heuristic thresholds are fixed, not fitted or calibrated. Results are not evidence of learned generalization or future profitability.
- XAUUSDT archive presence does not independently verify current live contract tradability.

## Reproduction

After extracting the accepted archive into `artifacts/binance_vision_historical/`:

```bash
python scripts/evaluate_binance_walk_forward.py \
  --data-dir artifacts/binance_vision_historical \
  --output artifacts/binance_walk_forward
```

The runner writes `walk-forward-report.json`. It evaluates BTC, ETH, SOL, TRX, and XAU separately. Do not combine symbols into one continuous series.


## Completed run — 2026-12-28

The workflow completed for all five symbols using 17,569 candles each. The 96-bar warmup left 17,472 out-of-sample observations per asset. The report artifact is `binance-walk-forward-report`, from [workflow run #6](https://github.com/hamsaram19-bot/SAMER-Neuromorphic-Engine/actions/runs/52171916343).

| Asset | Candidate rate | Win rate at 0 bps | Average gross / candidate | Average net / candidate at 5 bps |
|---|---:|---:|---:|---:|
| BTC | 35.44% | 49.21% | +0.24 bps | -4.76 bps |
| ETH | 43.65% | 48.49% | +0.38 bps | -4.62 bps |
| SOL | 49.09% | 48.29% | +0.42 bps | -4.58 bps |
| TRX | 10.63% | 50.59% | +1.00 bps | -4.00 bps |
| XAU | 16.81% | 47.70% | -0.36 bps | -5.36 bps |

**Interpretation:** the fixed shadow heuristic has weak gross expectancy in this one-candle study. At the illustrative 5 bps round-trip cost assumption, all five assets have negative average net return per candidate; 10 and 20 bps scenarios are more negative. These cost values are sensitivity assumptions, not verified exchange fee estimates. This run does not support live deployment or a profitability claim.

CI test suite: 118 tests passed; safe bootstrap completed with live execution disabled. The evaluator itself completed successfully and uploaded the report artifact.
