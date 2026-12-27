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
