# Historical Backtest & Validation Engine

## Purpose and safety boundary

The engine converts the existing causal candle shadow signal into a position-level historical simulation. It is research-only, has no exchange order adapter, and cannot enable live trading. A passing research threshold is not authorization to trade.

## Causality and execution

- The signal is computed only after candle t has closed.
- The earliest entry is candle t+1 open. No same-close fills.
- One open position per symbol; a new signal is considered only when flat.
- Position size is risk-budget based and capped by configured maximum leverage.
- Stop-loss and take-profit are attached to every simulated position.
- If stop and target both appear inside one OHLC candle, stop-loss is assumed first.
- If a candle opens beyond a stop or target, the open is used as the raw exit reference before adverse execution costs.
- Remaining positions are closed at the last available close.

## Cost and funding model

All costs are explicit inputs: fee bps per side, spread bps per side, and slippage bps per side. The CI run uses illustrative assumptions of 2 bps fee + 1 bps spread + 1 bps slippage per side (8 bps round-trip total). These are not verified Toobit fees or measured fills. Change them only with source-backed account tier / instrument data.

Funding is supported through timestamped events containing symbol, funding rate and mark price. Events must align to 15-minute candle boundaries. Positive funding is charged to longs and credited to shorts. When no funding archive is supplied, funding is not modeled; a zero funding total must not be interpreted as evidence that funding costs are zero.

## Sizing and portfolio constraints

Risk budget is a percentage of current cash equity. Quantity is limited by both stop-distance risk sizing and maximum notional leverage. The report records entries capped by leverage. This version supports one instrument at a time; it does not simulate cross-symbol shared margin, portfolio correlation, maintenance-margin tiers, liquidation, partial fills, exchange minimum quantities, tick sizes or queue position.

## Walk-forward validation

The historical window is split chronologically into contiguous test folds after a configurable warmup. Signal parameters are fixed and are not fitted on test data. Fold results are out-of-sample observations of the fixed heuristic, not evidence of machine-learning generalization.

The validation assessment requires at least 30 closed trades, positive net PnL after modeled costs, profit factor at least 1.1, maximum drawdown no greater than 20%, and at least 60% positive test folds. A failed criterion is reported with a reason code. Even RESEARCH_PASS_NOT_LIVE cannot authorize production or live order routing.

## Data provenance

The first automated run consumes the accepted six-month Binance Vision USD-M 15m archive. It is not Toobit data. Toobit public trades currently comprise only a short seed sample, and the historical Toobit candle endpoint previously returned a partial history. Toobit-specific conclusions require a complete, hash-verified Toobit OHLCV archive and corresponding funding history.

## Reproduction

    python -m pip install -e ".[dev]"
    python -m pytest -q
    python scripts/run_historical_backtest.py --data-dir artifacts/binance_vision_historical --output artifacts/historical_backtest --fee-bps-per-side 2 --spread-bps-per-side 1 --slippage-bps-per-side 1

The runner writes historical-backtest-validation.json with trades, costs, funding, equity curve, fold summaries, validation status and limitations.


## Toobit-specific data path

The engine can load a hash-verified Toobit 15m archive. Complete archives are required by default; partial contiguous ranges require the explicit `--allow-partial-toobit` flag and are always rejected by the validation gate. The six-month Toobit kline endpoint has so far returned only a recent contiguous segment (3,499 bars per allowlisted asset, about 19.9% of the requested six-month window). Such runs are diagnostic only and cannot pass validation.

Toobit funding is collected from the public `GET /api/v1/futures/historyFundingRate` endpoint. The endpoint paginates by descending record ID, with a maximum page size of 1,000. A regular settlement and a special-dividend record may share the same settlement timestamp; both records are retained and charged separately by the simulator. The collector pairs each settlement with an exact-time 1h mark-price kline open from `GET /quote/v1/markPrice/klines`. It fails closed if any funding settlement has no exact mark-price timestamp; it does not substitute a nearest mark price.

The Toobit collector uses public endpoints only and no API credentials. Funding data is supplied to the engine only when its JSONL SHA-256 manifest, source, symbol and row count validate. Funding rates and mark-price observations are venue-specific and must never be joined to Binance candles.

## Current limitations

The current baseline uses fixed 0.5% stop loss, 1.0% take profit, 0.5% equity risk budget, and 3x leverage cap. These are explicit research parameters, not optimized or recommended trading settings. Position sizing includes modeled stop-exit friction and both-side fees. The engine is not yet a full exchange execution emulator: liquidation/maintenance margin, contract multipliers and quantity step rounding, exchange min-notional rules, maker/taker fee tiers, order-book queue, latency and partial fills are not simulated. Exit timestamps are reported at the close of the 15m exit bar because OHLCV cannot identify the exact intrabar event time.


## Observed Toobit validation run — 2026-12-27

A public-only end-to-end run collected 3,499 contiguous Toobit 15m candles per contract from 2026-11-21 11:15 UTC through 2026-12-27 21:45 UTC. Against the requested six-month window this is 19.9157% coverage (14,070 candles missing); the internal recent segment itself had zero gaps. The same run collected and SHA-256-verified 60 days of exact-time funding + 1h mark-price observations: 180 regular settlements each for BTC/ETH/SOL/TRX and 360 for XAU (XAU period 4H). No credentials or orders were used.

The position-level Toobit run used 10,000 USDT initial equity independently per symbol, 0.5% risk budget, 3x leverage cap, 0.5% stop, 1.0% target, and illustrative 2 bps fee + 1 bps spread + 1 bps slippage per side. These execution costs are assumptions, not confirmed account fees or measured fills.

| Asset | Closed trades | Net win rate | Net PnL (USDT) | Return | Profit factor | Max drawdown |
|---|---:|---:|---:|---:|---:|---:|
| BTC | 432 | 32.64% | -2,509.09 | -25.09% | 0.788 | 28.17% |
| ETH | 455 | 35.82% | -1,022.33 | -10.22% | 0.923 | 16.21% |
| SOL | 443 | 33.41% | -2,170.25 | -21.70% | 0.833 | 24.78% |
| TRX | 94 | 40.43% | +256.86 | +2.57% | 1.090 | 3.97% |
| XAU | 116 | 32.76% | -768.31 | -7.68% | 0.802 | 12.69% |

All five symbols were rejected by the validation gate because the six-month market history is incomplete. In addition, TRX's profit factor (1.090) is below the 1.10 threshold. The four other symbols also had negative net PnL and profit factor below 1.0. Positive TRX PnL on this short sample is not sufficient evidence to promote the strategy.

Artifact: GitHub Actions run 52178216373, `toobit-historical-backtest-validation` (1.11 MB, SHA-256 verified by the GitHub artifact service). The run completed the full test, data collection, backtest, Safe Bootstrap, and artifact upload steps successfully. It contains the five candle archives, five funding archives and full trade-level report. This is a recent-window diagnostic, not a six-month Toobit backtest and not proof of actual fills.


## Incremental Toobit archive and contract-aware sizing — 2026-12-28

The repository now includes `scripts/update_toobit_incremental_archive.py` and `samer/market/incremental_toobit_archive.py`. The first run bootstraps a bounded recent window (default 900 closed 15m candles); later runs append only candles after the last committed open time. Each generation is content-addressed by SHA-256, and the manifest is atomically replaced last. Existing generations remain available, so an interrupted update cannot invalidate the previous committed generation. The updater refuses tampered archives, duplicate/missing candles, a non-contiguous continuation, and catch-up ranges larger than one safe 1,000-row API page. It uses public endpoints only and never submits orders.

**Persistence is a deployment requirement:** invoke the updater repeatedly against a durable mounted volume (for example, a Railway volume mounted at `/data/toobit`). A GitHub Actions runner filesystem is ephemeral; running this script in CI does not accumulate a long-term archive between runs. This code change provides the real append-safe collector, but it has not yet been deployed as a continuously running Railway service. Missed intervals beyond the bounded catch-up window require explicit recovery; the collector never silently fills them.

The backtest now accepts a hash-verified Toobit `exchangeInfo` snapshot via `--contract-specs`. It applies current contract multiplier, underlying `LOT_SIZE` minimum/step/maximum and contract-quantity precision. Reports now include both underlying quantity and contract quantity, plus counters for entries rejected by exchange constraints and entries rounded to exchange increments. The reported `MIN_NOTIONAL` field is preserved in the snapshot but is not enforced for quantity-based orders because Toobit documents it for `valueQuantity` submissions. Current filters are a snapshot, not historical effective-dated contract rules.

This is a material improvement in order-quantity realism, not a complete execution emulator. It still does not model historical maintenance-margin tiers/liquidation prices, mark-price-triggered stop execution, maker/taker queue position, partial fills, latency, market impact, or cross-symbol shared-margin interactions. Stop/target checks still use traded OHLC and conservatively assume stop-first when both levels are touched. Live trading remains disabled.
