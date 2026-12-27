# Multi-timeframe and OHLCV Flow-Proxy Research

## Objective

This experiment introduces a structurally different, deterministic shadow signal after the earlier single-candle heuristic failed net-cost validation. It does not replace the baseline or change any live settings.

## Signal architecture

### Multi-timeframe trend

- 15m: current completed candle return versus the prior 15m close.
- 1h: close-to-close return across the latest two fully completed UTC-aligned 1h aggregate candles.
- 4h: close-to-close return across the latest two fully completed UTC-aligned 4h aggregate candles.
- A candidate cannot receive directional trend confidence until all three horizons are available.
- Weighted trend contribution is predeclared at 20% / 30% / 50% for 15m / 1h / 4h, with fixed normalization scales. These are research heuristics, not fitted probabilities.

Higher-timeframe bars are formed only from complete, contiguous 15m candles aligned to UTC boundaries. Partial 1h/4h bars are never used as completed context. All feature inputs are from the current and prior candles.

### Candle-derived flow proxy (not true order flow)

The accepted historical archive contains OHLCV, quote turnover and trade count, but not buyer-initiated versus seller-initiated executions. Therefore the experiment explicitly does **not** claim to calculate true order-flow delta.

For each candle, close-location value is:

`CLV = (2 × close − high − low) / (high − low)`

The rolling flow-pressure proxy is the quote-turnover-weighted mean of CLV over the prior/current 32 candles. Current quote turnover relative to the preceding-window mean provides participation confirmation. Trade-count intensity is retained as context where present, but trade count has no buy/sell direction.

The flow channel is labelled `flow_proxy` throughout code and reports. It must not be presented as aggressor-side volume delta, order-book imbalance, or verified liquidity.

## Evaluation protocol

- One fixed, predeclared configuration; no grid search or parameter fitting.
- All five assets are evaluated independently: BTC, ETH, SOL, TRX, XAU.
- First 96 candles are warmup context; subsequent observations are scored in chronological 672-candle folds.
- Candidate outcome is the next 15m close-to-close return.
- Round-trip cost sensitivity: 5, 10, and 20 bps.
- Report includes candidate coverage, win rate, average gross/net bps, cumulative net bps, drawdown and regime breakdown.
- The six-month Binance archive has already been used by prior project research. The current model parameters are frozen, but this is not described as a pristine project-wide holdout.

## Safety and scope

- Shadow/research only. No account reads, order routing, Toobit API calls, order submission, or state mutation.
- No live settings are modified. `live_execution_permitted=false`.
- Binance data is not Toobit data.
- The one-candle mark-to-market score is not a real fill.
- Actual spread, slippage, latency, fees, funding, leverage, stop/target behavior, and portfolio interactions are not modeled.
- A positive result would only justify a separate review phase, not automatic promotion or live trading.

## Reproduction

```bash
python scripts/evaluate_multiframe_binance.py \
  --data-dir artifacts/binance_vision_historical \
  --output artifacts/multiframe_flow_proxy
```

The report is written to `multiframe-flow-proxy-report.json`.


## Completed evaluation — 2026-12-28

GitHub Actions run [#3](https://github.com/hamsaram19-bot/SAMER-Neuromorphic-Engine/actions/runs/52173824597) completed successfully. The workflow downloaded the checksum-verified Binance Vision archive, ran **126 tests**, ran the safe bootstrap, evaluated all five assets, and uploaded the report artifact `multiframe-flow-proxy-report`.

Each asset contributed 17,472 scored out-of-sample observations after the 96-candle warmup. The frozen signal produced negative average net expectancy for every asset at all tested costs.

| Asset | Candidates | Coverage | Win rate at 5 bps | Average gross bps | Average net at 5 bps | Average net at 10 bps |
|---|---:|---:|---:|---:|---:|---:|
| BTC | 3,726 | 21.33% | 36.12% | +0.346 | -4.654 | -9.654 |
| ETH | 2,967 | 16.98% | 37.82% | +0.076 | -4.924 | -9.924 |
| SOL | 3,516 | 20.12% | 39.36% | -0.323 | -5.323 | -10.323 |
| TRX | 4,941 | 28.28% | 26.23% | +0.220 | -4.780 | -9.780 |
| XAU | 4,703 | 26.92% | 25.86% | -0.082 | -5.082 | -10.082 |

At 20 bps the average net result is lower by another 10 bps per candidate for every asset. The 5 bps net win rates are also low; no asset approaches positive net expectancy.

**Decision: no-go.** The new multi-timeframe/candle-flow-proxy signal is not promoted. It remains research-only. The result is not Toobit performance, and the final data segment is not a pristine project-wide holdout because this archive was examined in prior phases. True aggressor-side order-flow data remains a separate data-ingestion requirement.

Artifact: [download report from GitHub Actions](https://github.com/hamsaram19-bot/SAMER-Neuromorphic-Engine/actions/runs/52173824597).
