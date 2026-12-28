# Toobit TRX / XAU Targeted Shadow Diagnostics

## Purpose

Investigate why the current 30-day, 15-minute OHLCV shadow benchmark has weak net results for TRX and XAU. This is a read-only research extension. It does not alter the production signal, Supabase rows, exchange permissions, or execution paths.

## Evaluation design

For TRX and XAU only, the hourly Toobit shadow workflow runs a predeclared sensitivity set:

| Variant | Volume surge ratio | Candidate score threshold |
|---|---:|---:|
| Baseline | 1.20 | 0.25 |
| Relaxed volume | 1.10 | 0.25 |
| Strict volume | 1.40 | 0.25 |
| Relaxed score | 1.20 | 0.20 |
| Strict score | 1.20 | 0.30 |

Each variant is evaluated chronologically with a 32-candle warmup and 96-candle test folds. Metrics are reported at 2 and 5 bps assumed round-trip costs, including candidate coverage, win rate, average gross/net bps, cumulative net bps, drawdown, positive-fold count, median fold net return, and individual fold results.

The same 30-day sample is reused to compare the predeclared variants. This is an exploratory sensitivity analysis, not an untouched holdout and not a parameter optimizer. No variant is selected as a winner, persisted, or promoted. The existing model remains unchanged.

## Interpretation guide

- If relaxing volume confirmation increases candidates but worsens net expectancy, the signal may be relying on volume spikes to avoid weak setups.
- If stricter volume improves per-candidate expectancy but leaves few candidates or unstable folds, the evidence is not sufficient to deploy it.
- If score-threshold changes alter outcomes materially, the candidate gate is sensitive and requires more independent history.
- A positive aggregate with few positive folds is not robust evidence. Inspect fold dispersion and both cost assumptions.
- If all variants remain negative, do not keep lowering thresholds to force more trades. The result is a no-go for this signal path on that asset until a new hypothesis is tested on independent data.

## Safety and limitations

- Public Toobit USDT-M candles only; no private account endpoints or credentials.
- No orders, database writes, model training, model promotion, or production setting changes.
- Close-to-close next-15m labels are not executable fills.
- 2/5 bps are assumptions, not verified Toobit fees or slippage.
- Funding, spread, market impact, latency, liquidation and portfolio exposure are excluded.
- Reusing one month for multiple variants creates selection risk; results must not be interpreted as proof of future profitability.


## Fusion score and gate diagnostics

The targeted report includes a separate audit built from one replay with the score threshold set to zero. It applies a fixed score-threshold grid (0.20, 0.25, 0.30, 0.50, 0.60, 0.65, 0.70, 0.80, 0.90, 1.00) to identical valid fusion scores. It reports score quantiles, confidence quantiles, valid versus confidence-eligible score counts, gate phase counts, and valid evidence-channel combinations.

This separates three effects that must not be conflated:

1. **Fusion validity / evidence availability:** whether enough current, valid channels exist.
2. **Minimum confidence:** whether the fusion confidence meets the separate confidence floor (currently 0.50).
3. **Candidate score threshold:** whether the absolute fusion score reaches the selected threshold.

In the 2026-12-28 manual benchmark, TRX had 721 confidence-eligible valid nonzero scores and XAU had 918. Their minimum absolute scores were approximately 0.6200 and 0.6253 respectively; consequently 0.20/0.25/0.30 all produced identical counts. This shows those three score thresholds were non-binding on that sample. The expanded threshold grid is diagnostic only: it does not change ReplayConfig defaults, production settings, or execution behavior.


## Fixed score-threshold walk-forward comparison

The TRX/XAU report now includes a separate chronological walk-forward grid at
score floors 0.25 (current reference), 0.65, 0.70, 0.80, 0.90 and 1.00. Every
threshold uses identical 32-bar warmup and 96-bar test-fold boundaries, the
same Toobit candles, the same volume surge ratio (1.20), the same confidence
floor (0.50), and both 2/5 bps assumed round-trip costs. Only the candidate
score floor changes. Each threshold reports total candidates, win rate after
cost, average gross/net bps, cumulative net bps, max drawdown, positive-fold
count/ratio, median fold net, and individual fold metrics.

This design answers whether stricter score selection improves results on
matching chronological test segments, rather than merely reducing signal
count. It is still retrospective: the rolling 30-day sample has already been
reviewed, so even later folds are not an untouched prospective holdout. No
threshold is automatically selected, no defaults are changed, and the result
has no execution effect. Confidence remains fixed at 0.50 in this comparison;
it is not being tuned alongside the score threshold.
