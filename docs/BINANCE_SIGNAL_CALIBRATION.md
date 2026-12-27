# Binance OHLCV Signal Calibration

## Research-only scope

This phase changes only the shadow OHLCV signal path. It does not change order routing, account access, Toobit adapters, live execution permissions, or persistent trading state. The accepted Binance Vision six-month 15m archive is the only input; results are not Toobit performance.

## Signal correction

The prior candle experiment treated the volatility specialist's negative value as a directional vote. That mechanically biased the fused score downward regardless of whether momentum was positive or negative. In this OHLCV-only path, volatility is now a risk modifier that reduces trend confidence in the high-volatility regime; it no longer casts a bearish vote.

Directional evidence now consists of:
- **Multi-horizon momentum:** weighted one-, four-, and sixteen-candle close returns, normalized and bounded before fusion.
- **Volume confirmation:** the current candle's volume is compared with the mean of up to 32 prior candles. It confirms the momentum direction only when volume reaches the configured surge multiple. It is not aggressor-side order flow or order-book liquidity.

No synthetic spread, bid/ask, or depth is introduced. If trend or volume evidence is unavailable, the fusion gate does not manufacture a candidate.

## Calibration protocol

- One shared parameter set is selected across BTC, ETH, SOL, TRX, and XAU; no per-symbol parameter fitting.
- The first 70% of each chronological series is used for parameter selection.
- The final 30% remains locked until the shared configuration is selected.
- A predeclared 36-configuration grid explores high-volatility threshold, candidate score threshold, minimum confidence, and volume-surge ratio. The baseline configuration is included.
- Selection maximizes median per-asset average net bps at a declared 10 bps round-trip cost.
- Acceptance requires positive median validation net expectancy, at least four of five assets positive, and at least 1% candidate coverage for every asset.
- The selected configuration and unchanged baseline are both evaluated on the locked final 30%, at 5, 10, and 20 bps round-trip cost assumptions.

The final 30% is never used to select parameters. A failed validation gate is a no-go regardless of holdout results. A positive validation result is not sufficient by itself; the holdout must also be assessed independently.

## Limitations

- One next-15m close-to-close holding interval; not executable fills.
- No Toobit data, order book, spread, slippage, latency, actual commissions, funding, leverage, stops, take-profits, portfolio aggregation, or position sizing.
- Volume is candle volume, not buyer/seller aggressor flow.
- The model is a deterministic heuristic, not a trained neural or neuromorphic network.
- A passing historical study would still require further independent periods, realistic execution-cost modeling, paper execution, and explicit later approval before any live capability.
- The workflow always reports `live_execution_permitted=false`; it does not edit production settings.

## Reproduction

```bash
python scripts/calibrate_binance_signal.py \
  --data-dir artifacts/binance_vision_historical \
  --output artifacts/binance_signal_calibration
```

The report is written to `signal-calibration-report.json`.


## Completed calibration — 2026-12-28

GitHub Actions completed the 36-configuration shared grid and locked holdout evaluation for all five symbols. The calibration gate **failed** and the optimizer retained the baseline parameters; no configuration qualified for promotion.

- Validation segment: first 70%; selection cost assumption: 10 bps round trip.
- Validation median per-asset average net expectancy: **-9.945 bps per candidate**.
- Positive validation assets: **0 of 5**.
- Minimum candidate coverage across assets: **25.83%** (coverage was not the reason for rejection).
- Rejection reasons: non-positive median net expectancy and fewer than four assets with positive validation expectancy.

The frozen baseline was then evaluated on the untouched final 30% (5,270 observations per asset):

| Asset | Candidates | Coverage | Win rate at 5 bps | Average gross bps | Average net at 5 bps | Average net at 10 bps |
|---|---:|---:|---:|---:|---:|---:|
| BTC | 1,370 | 26.00% | 41.46% | +1.598 | -3.402 | -8.402 |
| ETH | 1,342 | 25.46% | 40.91% | +3.419 | -1.581 | -6.581 |
| SOL | 1,298 | 24.63% | 41.45% | +0.868 | -4.132 | -9.132 |
| TRX | 1,349 | 25.60% | 29.21% | +0.434 | -4.566 | -9.566 |
| XAU | 1,503 | 28.52% | 33.33% | +0.458 | -4.542 | -9.542 |

At 20 bps, average net expectancy was also negative for every asset. The locked holdout therefore confirms the no-go decision. The model was **not promoted**, and no live or Toobit configuration was changed.

Evidence: [calibration workflow run #4](https://github.com/hamsaram19-bot/SAMER-Neuromorphic-Engine/actions/runs/52172817591), report artifact `binance-signal-calibration-report` (30-day retention).


## Next signal architecture — multi-timeframe plus real trade-flow contract

The research branch introduces a separate causal multi-timeframe component. It computes normalized returns over 1, 4 and 16 closed 15m bars (15m, 1h and 4h horizons), reports directional agreement, and uses that agreement to qualify trend confidence. The candle replay now consumes this component rather than embedding the horizon arithmetic in the evidence builder.

A separate `trade_flow` module defines a strict contract for real trade prints. It aggregates buy/sell notional imbalance only when each print already has an authoritative aggressor side, a valid timestamp, price and quantity. It rejects missing/ambiguous side labels, out-of-window timestamps, non-chronological data and insufficient samples.

**Important integration boundary:** the existing Toobit `trade` WebSocket topic is available as a transport, but its exact message schema and aggressor-side semantics have not been verified in this repository. Therefore this phase does not guess field names, wire this evidence into live decisions, or treat candle volume as order flow. The trade-flow specialist remains an isolated, testable research interface until an authoritative Toobit schema is verified and mapped by an explicit adapter.

No order routing, credentials, Toobit execution permissions, persistent state, or live settings are changed. This branch is research-only; its model still requires a new walk-forward comparison before any promotion decision.


## Toobit USDT-M public trade stream validation

The official Toobit USDT-M WebSocket market-stream documentation specifies the `trade` topic envelope and `data[]` fields:
- `v`: trade identifier
- `t`: trade timestamp in milliseconds
- `p`: price
- `q`: quantity
- `m`: documented as `true = buy`, `false = sell`

The parser in `samer.exchange.toobit_ws.parse_toobit_trade_message` validates the envelope/topic, expected symbol, array/object structure, unique trade IDs within a frame, chronological non-negative timestamps, positive finite Decimal price/quantity, and strict boolean `m`. The resulting `TradePrint.trade_side` preserves only the exchange-documented buy/sell side.

**Semantic limitation:** the public USDT-M page does not explicitly define `m` as buyer-maker, seller-maker, taker side, or aggressor side. The code therefore does not call it aggressor flow. The isolated `trade_side_flow` evidence carries the reason code `aggressor_semantics_unverified` and is not connected to candle replay, fusion, or execution. This prevents an unverified semantic assumption from influencing signal direction.

The six-month model evaluation continues to use the verified Binance Vision OHLCV dataset only. No historical Toobit trade-print archive is present, so no claim is made that the trade-side specialist has been backtested or that Binance candles represent Toobit execution prices. Before any signal integration, obtain authoritative clarification of `m` semantics or a documented taker-side field, collect timestamped Toobit prints, and run a separate out-of-sample evaluation with exchange-specific costs.

No live order capability, credentials, or execution settings are changed.


## Multi-timeframe model — six-month OOS walk-forward result

The pull-request evaluation completed successfully using the same verified Binance Vision USDⓈ-M 15m dataset (17,569 candles per asset; 17,472 scored observations after 96-bar warmup). This evaluates the new fixed multi-timeframe OHLCV model only; the Toobit trade-side parser is not part of this historical simulation because no Toobit trade-print archive is available.

| Asset | Candidate rate | Gross win rate | Avg gross / candidate | Avg net / candidate at 5 bps | Avg net / candidate at 10 bps |
|---|---:|---:|---:|---:|---:|
| BTC | 26.02% | 47.58% | +0.525 bps | -4.475 bps | -9.475 bps |
| ETH | 25.08% | 47.08% | +1.202 bps | -3.798 bps | -8.798 bps |
| SOL | 24.80% | 45.26% | -0.252 bps | -5.252 bps | -10.252 bps |
| TRX | 26.05% | 49.85% | +0.266 bps | -4.734 bps | -9.734 bps |
| XAU | 28.94% | 48.05% | -0.082 bps | -5.082 bps | -10.082 bps |

At 20 bps round-trip, average net per candidate was respectively -19.475, -18.798, -20.252, -19.734 and -20.082 bps. All five assets are negative after even the illustrative 5 bps round-trip cost. Compared with the prior single-horizon baseline, gross average improved on BTC and ETH but deteriorated on SOL, TRX and XAU; this is not a robust cross-asset improvement.

**Decision: reject promotion.** The new multi-timeframe model does not demonstrate positive net expectancy after the modeled costs. It remains research-only. The evaluation does not include actual exchange fills, Toobit spreads, fees, funding, market impact, latency, or portfolio-level overlapping positions; Binance is the research venue and is not a proxy for Toobit execution. The separate Toobit trade-side parser passed unit tests but has not been wired into inference or evaluated on historical Toobit prints.


Documentation ambiguity found during parser review: the USDT-M page's prose describes `v` as a globally incremented unique transaction ID, while the inline comment beside the sample payload labels `v` as "Volume". The parser therefore preserves `v` as an opaque `exchange_reference`; it does not depend on uniqueness or interpret it as a numeric volume/sequence. This ambiguity must be clarified against an authoritative schema or verified live sample before using `v` for deduplication or sequence-gap detection.
