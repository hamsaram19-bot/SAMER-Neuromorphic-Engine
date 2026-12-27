# Toobit integration — Phase 3

This phase implements a **read-only** USDT-M adapter.

## Official API contract used
- REST base: https://api.toobit.com
- Server time: GET /api/v1/time
- Contract metadata: GET /api/v1/exchangeInfo
- Futures balances: GET /api/v1/futures/balance (USER_DATA)
- Positions: GET /api/v1/futures/positions (USER_DATA)
- Open orders: GET /api/v1/futures/openOrders (USER_DATA)
- WebSocket: wss://stream.toobit.com/quote/ws/v1
- Signed USER_DATA requests use X-BB-APIKEY and lowercase HMAC-SHA256 over the ordered query string, including timestamp and recvWindow.

## Asset allowlist
Only USDT-settled, linear contracts whose live metadata reports underlying in BTC, ETH, SOL, XAU, TRX and status TRADING are returned. This is a metadata filter, not a guarantee that every asset family is currently listed. No guessed symbol aliases are accepted.

## Quantity validation
For contract quantity q, underlying quantity is q × contractMultiplier. The adapter checks LOT_SIZE.minQty, LOT_SIZE.stepSize, and minTradePrecision using Decimal arithmetic. Contract metadata is authoritative; hard-coded minimum sizes are prohibited.

## Safety boundary
The adapter exposes no order placement, cancellation, leverage mutation, margin mutation, TP/SL mutation, close, or reverse methods. WebSocket data is informational only until freshness, sequence/gap, reconnect and clock-health controls are added and tested. A failed or stale feed must not be used for trading.

## Runtime
Install optional WebSocket support with `pip install -e ".[ws,dev]"`. REST read-only functionality uses the Python standard library. Never put API credentials in source, state.json, or logs. Use a read-only API key for this phase.


## Order-book snapshot safety

The USDT-M WebSocket `depth` topic provides partial-book snapshots with bid/ask levels, a source timestamp (`t`), an informational version string (`v`), and a first-frame marker (`f`). Each reconnect starts from a new first snapshot (`f=true`); the consumer replaces the prior partial book atomically with that snapshot. Prices and quantities are parsed with `Decimal`, and malformed, stale, empty-sided, duplicate, non-monotonic, or crossed books are rejected.

The REST `GET /quote/v1/depth` response contains timestamp and levels but no shared sequence identifier. The `diffDepth` WebSocket topic provides incremental changes (zero quantity deletes a level), while its `v` version is explicitly not guaranteed unique. Therefore this engine does **not** merge REST depth with `diffDepth`, does not infer sequence continuity from `v`, and does not expose a reconstructed full-depth book. It uses only complete, bounded WebSocket partial-depth snapshots and replaces the local view on every accepted frame. A reconnect is accepted only after a fresh first snapshot. Trading remains disabled.


## Order-book store lifecycle

`OrderBookStore` keeps one immutable partial-depth snapshot per subscribed symbol. Replacements require a strictly newer source timestamp; equal timestamps are rejected conservatively because Toobit's depth version is not a guaranteed unique sequence. Reads evict stale or materially future-dated books. The reconnecting consumer clears subscribed symbols before each connection attempt and in the stream's `finally` block, so a dropped or cancelled connection cannot leave an apparently usable stale book in memory. This store is an in-memory market-data cache, not persistent trading state or a full-depth reconstruction.


## Read-only microstructure diagnostics

`compute_order_book_metrics` calculates best-bid/ask mid-price, absolute spread, spread in basis points, summed visible bid/ask quantities, and quantity imbalance over a configurable number of levels. Optional buy/sell sweep estimates walk the visible asks/bids for a requested quantity and report VWAP and estimated slippage only when the requested amount is fully covered by the snapshot. Insufficient visible depth is explicitly flagged; partial fills are never presented as complete estimates.

**Unit boundary:** quantities and target quantities retain the raw quantity unit supplied by the depth payload. This module does not infer underlying units, contract multipliers, quote notional, fees, funding, or executable order sizes. Those require verified contract metadata and exchange semantics. Metrics are diagnostics only: they do not generate signals, authorize trades, or submit orders.


## Freshness-gated market observer

`MarketObserver` is the read-only bridge between `OrderBookStore` and the microstructure calculator. It returns diagnostics only when the requested symbol has a currently fresh snapshot; missing or expired data returns `None` rather than a zero-valued or stale metric. Configuration validates depth-level and spread thresholds. The observer does not mutate the book, infer contract units, emit trading signals, or call private exchange endpoints.


## Historical market-data ingestion (read-only)

The public USDT-M candle source is `GET /quote/v1/klines` on `https://api.toobit.com`. Supported request fields are the exact contract `symbol`, `interval`, optional `startTime` / `endTime` in milliseconds, and `limit` (maximum 1000). The adapter resolves each asset to a current `TRADING`, linear, USDT-quoted contract from `exchangeInfo`; it never guesses aliases. If a requested asset (including XAU or TRX) is absent from current eligible metadata, collection fails closed for that asset rather than substituting a spot symbol or another instrument.

`validate_klines` parses the exchange array with Decimal prices/volume, enforces positive OHLC prices, non-negative volume, valid OHLC bounds, interval-aligned strictly increasing unique open timestamps, and reports missing intervals as gaps without synthesizing candles. Empty, malformed, mixed-asset, or out-of-order input is rejected. Fixed-duration intervals are supported for gap checks; monthly bars are deliberately excluded because their duration is calendar-dependent. Data must retain source, exact exchange symbol, interval, retrieval time, and requested range when persisted by a future dataset job. The current implementation validates and returns data in memory; it does not claim that a historical dataset has already been downloaded or archived.

This path is public/read-only and does not use API credentials or expose order methods. The final in-progress candle must be excluded from out-of-sample labels by the evaluation job; the collector's raw response alone does not establish candle finality.


## Paginated dataset archive

`collect_and_archive` requests a caller-bounded inclusive time range in pages of at most 1000 candles, advances by one interval from the last returned open timestamp, and stops on an empty/short page. Every page must progress chronologically. The validated result is written as deterministic JSONL with Decimal values serialized as strings; a manifest records source, exact contract symbol, interval, retrieval time, requested range, candle count, explicit gaps, and SHA-256. Data is written atomically and the manifest is published last as the archive commit marker. Existing archive paths are never overwritten. The collector is a library capability; no unattended or live data download is implied until a caller supplies a time range and destination.


The historical collector pages backward from the requested end timestamp. Each archived manifest includes expected/missing candle counts and coverage in parts per million; a dataset is complete only when the requested aligned range is fully covered. Partial archives remain labeled partial and must not be used as a full six-month walk-forward dataset.


### Observed public historical coverage

A live collection run on 2026-12-27 confirmed active linear USDT-M symbols for BTC, ETH, SOL, TRX, and XAU. The six-month 15m request expected 17,569 candles per symbol. The endpoint yielded 3,499 contiguous candles per symbol, from 2026-11-21 10:00 UTC to 2026-12-27 20:30 UTC (19.9157% coverage); a direct query for the oldest requested window returned no rows. The collector records each dataset as partial, including missing counts and SHA-256. Do not feed these partial artifacts to a six-month walk-forward evaluation. The run artifact is retained in GitHub Actions for 30 days.


## Supplemental mark-price and index-price history probe

The read-only client exposes:
- `GET /quote/v1/markPrice/klines` using the exact verified futures contract symbol;
- `GET /quote/v1/index/klines` using the documented index-pair form derived from the verified contract underlying and quote asset when the live metadata's index field contains only the base asset.

Both APIs accept `from`, `to`, `interval`, and `limit` (maximum 2000). Their data is not traded contract OHLCV and does not provide traded volume.

A live probe on 2026-12-27 tested the oldest 10-day segment of the six-month 15m request and a recent-window control for BTC, ETH, SOL, TRX, and XAU. All five assets returned zero rows in the oldest window for both mark and index price. All five returned five rows in the recent control for both endpoints. Therefore the endpoints are reachable but do not supply the missing oldest segment; they cannot complete the six-month historical dataset.

A separate Binance cross-venue dataset is a possible research benchmark, not a Toobit substitute. Any such data must retain venue, instrument type, contract identity, and source provenance and must not be used to claim Toobit execution-price, traded-volume, fee, or funding results.


## Bounded public trade-stream probe

`scripts/probe_toobit_trade_stream.py` performs a short, public-only connection to the documented USDT-M `trade` topic. It resolves exact currently eligible contract symbols through public `exchangeInfo`, subscribes to BTC/ETH/SOL/TRX/XAU when available, validates incoming frames with `parse_toobit_trade_message`, and emits aggregate counts and timestamp bounds only. It does not save raw prints, use API credentials, access account streams, or submit orders.

The GitHub Actions workflow `.github/workflows/toobit-public-trade-probe.yml` runs this bounded probe for relevant pull-request changes and can also be started manually. Its artifact is a short-lived schema/availability diagnostic, not a market-history dataset. A successful connection confirms only that the public transport and observed payloads were reachable during that window; it does not establish historical completeness, aggressor-side semantics, execution quality, or strategy profitability.


### Observed public trade-stream probes — 2026-12-27

A bounded 25-second read-only probe connected to the public USDT-M endpoint `wss://stream.toobit.com/quote/ws/v1`. Public `exchangeInfo` resolved all five allowlisted contracts. The first probe received 149 valid trade-topic frames and 467 parsed prints. A later parser-validation probe received 159 frames and 477 prints. No parser errors or unexpected-symbol frames were recorded in these successful captures. No credentials were used, no raw exchange frames were retained by the diagnostics probe, and no orders were submitted.

The initial parser treated `m=true` as buy and `m=false` as sell according to the WebSocket page's inline description. A cross-check against the public REST `GET /quote/v1/trades` endpoint (which documents `ibm` as `isBuyerMaker`) identified a more precise interpretation. Across two independent cross-check probes and five contracts, 547 exact matches on timestamp, price and quantity were compared: all 547 had WebSocket `m == REST ibm`, with zero opposite matches. The implementation therefore preserves `m` as `buyer_is_maker`; inferred taker/aggressor side is the inverse. Because the WebSocket page's prose/sample annotation is inconsistent, this is strong repeated live evidence, not a substitute for written confirmation from Toobit.

| Contract | First-probe prints | Buyer-is-maker true | Buyer-is-maker false | REST/WS exact matches across two probes | Same mapping |
|---|---:|---:|---:|---:|---:|
| BTC-SWAP-USDT | 152 | 70 | 82 | 103 | 103 |
| ETH-SWAP-USDT | 104 | 59 | 45 | 113 | 113 |
| SOL-SWAP-USDT | 82 | 44 | 38 | 111 | 111 |
| TRX-SWAP-USDT | 61 | 29 | 32 | 102 | 102 |
| XAU-SWAP-USDT | 68 | 40 | 28 | 118 | 118 |
| **Total** | **467** | **242** | **225** | **547** | **547** |

The first probe's corrected inferred taker-side counts are the inverse: taker sells equal buyer-is-maker true (242), and taker buys equal buyer-is-maker false (225). The second cross-check probe received 448 prints and 144 frames, with 272 exact matches. The third probe received 477 prints and 159 frames, with 275 exact matches. The third probe's per-symbol taker-side counts were BTC 82 buy/70 sell, ETH 49/51, SOL 42/43, TRX 33/32, XAU 33/42. These are brief samples, not a strategy signal or representative daily distribution.

The parser and trade-flow aggregation now represent maker side explicitly and derive taker side as its inverse. This specialist remains isolated from candle replay, signal fusion and execution. Short-window REST/WS agreement does not establish a continuous complete history, exchange-wide guarantees, execution quality or profitability.

Artifacts: GitHub Actions runs `52175686476` (initial schema probe), `52175885782` (first REST/WS side cross-check), and `52176059956` (repeat side cross-check). Each diagnostic artifact is retained for 7 days. Unit CI passed 132 tests on the corrected parser/flow implementation and `deploy.py` reported `SAFE_BOOTSTRAP`, with live execution not permitted. The separate six-month Binance OHLCV walk-forward also completed successfully; its negative net results remain unchanged and the multi-timeframe model is not approved for promotion.


## First normalized Toobit public trade dataset

The new bounded collector workflow completed a 60-second subscription on 2026-12-27. It saved 702 normalized public trade prints across all five verified contracts, from 363 valid frames, with no parser/transport errors. Per-symbol counts: BTC 279, ETH 146, SOL 118, TRX 77, XAU 82. The inferred taker-side totals in this sample were 330 buys and 372 sells; this short snapshot is not a predictive signal.

The subscription's initial recent-trades batch means exchange timestamps span 2026-12-27 21:43:11.055 UTC through 21:47:40.713 UTC, although the active collection window was 21:46:40.671–21:47:45.939 UTC. The dataset preserves that distinction and does not claim complete coverage of the timestamp span.

Archive manifest:
- SHA-256 of trades.jsonl: `4e99a9a3e76d698457ec0c293e332d415e86be6c76b8f270293a38614231e1f5`
- 702 rows; independent downloaded-artifact verification reproduced the same SHA-256 and line count.
- Public prints only; no API credentials, account stream, user/account identifiers, or orders.
- The exchange reference `v` remains opaque and is not used for deduplication.

Artifact: GitHub Actions run `52176276869`, `toobit-public-trade-dataset`, 30-day retention. This is a small seed sample only. It is not sufficient for model training or a Toobit-specific walk-forward evaluation. The manual workflow supports a bounded five-minute collection; repeated captures must be accumulated with explicit provenance and gap checks before research use.


## Historical funding and mark-price collection

The public USDT-M market-data documentation exposes `GET /api/v1/futures/historyFundingRate`, paginated by descending record `id` with a maximum page size of 1000. The response includes `symbol`, `settleTime`, `settleRate`, `period`, and `fundingType`. A regular funding settlement and a special-dividend record may share the same settlement timestamp; both IDs are preserved and both cashflows are applied by the backtest engine.

Funding history does not itself include the mark price used to calculate the notional cashflow. The collector therefore joins each settlement only to an exact-timestamp public mark-price kline from `GET /quote/v1/markPrice/klines`, using the 1h candle open at the settlement timestamp. It paginates backward because the endpoint may return only the newest page. No nearest timestamp, traded close, or Binance mark price is substituted. Any unmatched settlement causes that asset's archive to fail closed.

The collector writes normalized JSONL and a SHA-256 manifest per contract. The 60-day automated collection window is intentionally aligned to the current contiguous Toobit OHLCV history, not represented as a six-month funding archive. All endpoints are public; no API key or secret is used. Historical mark-price coverage is not assumed complete beyond the observed verified range.


### Observed 60-day funding archive and recent-window backtest

The successful public collector run (2026-12-27) produced exact-timestamp 1h mark-price matches for every funding settlement in the 60-day request:
- BTC, ETH, SOL and TRX: 180 records each, period 8H.
- XAU: 360 records, period 4H.
- No missing mark-price matches, no credentials and no order submissions.

The companion six-month 15m kline request still returned only 3,499 recent contiguous candles per asset (19.9157% coverage, zero internal gaps), from 2026-11-21 11:15 UTC through 2026-12-27 21:45 UTC. Therefore the engine ran a Toobit recent-window diagnostic using actual Toobit candles and funding cashflows, but its validation gate rejected every asset because the six-month history was incomplete. See docs/HISTORICAL_BACKTEST_VALIDATION.md for trade-level metrics and reasons.
