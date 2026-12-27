# Build Roadmap and Acceptance Gates

Each phase is a separate work package. A phase is not complete because files were written; it is complete only when its acceptance evidence exists. No phase silently authorizes the next.

## Phase 1 — Architecture and contracts

**Status:** Documentation baseline being established.

Deliverables:
- project charter and scope;
- module boundaries and event flow;
- safety and risk invariants;
- state schema and recovery contract;
- implementation sequence and measurable gates.

Exit gate:
- owner reviews and approves the architecture;
- unresolved Toobit capabilities are explicitly listed rather than assumed;
- no implementation or live actions are represented as complete.

## Phase 2 — Minimal runtime foundation

Deliverables:
- Python package skeleton and dependency policy;
- typed configuration loaded from environment;
- structured redacted logging;
- compact state store with atomic writes, validation, migration, and process lock;
- `deploy.py` safe preflight and health output;
- CI lint/type/unit-test workflow.

Acceptance:
- fresh boot creates OBSERVE-only state;
- no secrets in repository, state, or logs;
- corrupt state and missing configuration fail safely;
- measured memory use is recorded and remains under the 500 MiB hard ceiling;
- no exchange order methods are implemented or callable yet.

## Phase 3 — Toobit read-only connectivity and instrument discovery

Deliverables:
- REST client with TLS, signing, timeouts, rate limiting, and redaction;
- WebSocket market client with reconnect/backoff/heartbeat;
- verified contract metadata mapping for BTC, ETH, SOL, XAU, TRX;
- account/position/order read and reconciliation adapters where permissions allow.

Acceptance:
- public feed tests with recorded fixtures;
- authenticated read test without exposing credentials;
- instrument rules and rate limits captured from current exchange responses/docs;
- unsupported contracts clearly disabled;
- stale feed, sequence gaps, and API errors block candidate freshness;
- no order submission capability.

## Phase 4 — Market features and neuromorphic inference (shadow only)

Deliverables:
- bounded feature extraction and regime classification;
- decaying evidence traces;
- specialist evidence channels and fusion;
- confidence calibration and reason codes;
- phase gating and deterministic replay.

Acceptance:
- no look-ahead leakage in replay tests;
- deterministic replay yields repeatable decisions;
- stale/missing evidence lowers validity and cannot increase confidence;
- regime-separated walk-forward evaluation is reported;
- shadow mode cannot call private order endpoints.

## Phase 5 — Risk, sizing, and protection capability proof

Deliverables:
- contract-aware sizing and conservative rounding;
- drawdown, aggregate exposure, correlation, and margin controls;
- fee/funding/slippage cost guard;
- Toobit-specific proof of attached/atomic SL+TP semantics per contract/order type;
- protection verification and emergency policy design.

Acceptance:
- property tests show size never exceeds risk budget;
- minimum quantity that exceeds risk budget is rejected;
- all hard risk limits are deterministic and cannot be changed by the model;
- protection semantics are proven with docs and non-live/safe exchange capability tests;
- if protection-before-entry cannot be guaranteed, live entries remain permanently disabled for that path.

## Phase 6 — Execution state machine in simulation

Deliverables:
- idempotent order lifecycle and client IDs;
- simulated adapter and fault-injection harness;
- protected entry/exit, cancel/replace, reconciliation, and reversal state machines;
- staged profit-taking and break-even after costs;
- kill switch and degraded-state behavior.

Acceptance:
- duplicate submissions are prevented under timeout/retry tests;
- no simulated entry can exist without both protection legs;
- reversal confirms prior exposure state before opposite entry;
- disconnects and partial fills reconcile correctly;
- every transition has auditable reason codes.

## Phase 7 — Post-trade learning and evaluation

Deliverables:
- realized outcome ingestion including fees and funding;
- bounded Actor-Critic updates in shadow mode;
- model/version registry in compact state;
- rollback and promotion workflow.

Acceptance:
- reward is net of realized costs;
- no learning update changes hard risk limits;
- out-of-sample and walk-forward results beat defined baselines after costs;
- drawdown, tail loss, turnover, and regime robustness are reviewed;
- model promotion is explicit and reversible.

## Phase 8 — Operator interface and reporting

Deliverables:
- searchable five-family symbol view;
- live status and feed/reconciliation/protection indicators;
- open/closed positions and order lifecycle;
- realized/unrealized PnL, fees, funding, and reason for each close/loss;
- clear separation of live, paper, and shadow data.

Acceptance:
- every reported fill/PnL item traces to exchange records;
- estimated values are labeled;
- stale or missing data is visible, not shown as zero;
- interface is usable on iPhone-sized screens and supports Persian RTL where needed.

## Phase 9 — Controlled live readiness

Prerequisites:
- phases 2–8 accepted;
- current Toobit API behavior verified;
- no unresolved critical/high security findings;
- exchange account permissions minimized;
- deployment secret handling verified;
- resource limits measured under stress;
- operator reviews the risk policy and live runbook.

Acceptance:
- explicit separate approval for live activation;
- preflight passes with real authenticated read data;
- kill switch and emergency procedures tested;
- initial exposure caps are conservative and independently verified;
- first live order, if separately authorized, is monitored and reconciled end-to-end.

**Important:** Approval of Phase 1 is not approval for live trading, deployment, credentials handling, or subsequent phases.


## Phase 4 — Market features and neuromorphic inference (shadow only)

**Current implementation slice:** deterministic order-book feature extraction (mid-price, spread, visible depth imbalance, prior-observation return and bounded mean absolute return), deterministic heuristic regime labels, and bounded exponential-decay evidence traces. These components do not generate orders, access private exchange endpoints, or alter risk limits.

**Still required before Phase 4 acceptance:** specialist evidence channels and fusion, explicit validity/expiry handling across features, confidence calibration, phase-gate enforcement, and deterministic replay/walk-forward tests. No claim of Phase 4 completion is made yet.


**Additional implementation slice:** three independent shadow specialists (trend, liquidity/depth, volatility), expiry-aware weighted evidence fusion with disagreement penalty, and a phase gate restricted to `OBSERVE` / `CANDIDATE`. Invalid, future-dated, expired, duplicate, or zero-confidence evidence cannot promote a candidate. The gate has no transition to risk authorization or execution.


**Replay implementation slice:** `replay_shadow` replays one symbol in strictly increasing event-time order. Each record is computed from its current snapshot and prior observations only; prefix replay must exactly match the same prefix of a longer replay. Mixed-symbol and non-monotonic streams are rejected. The replay is pure, read-only, and restricted to OBSERVE/CANDIDATE outputs.


**Walk-forward evaluation slice:** chronological expanding-prefix replay with contiguous out-of-sample windows; candidate direction at observation t is scored against the next observation's mid-price change. Round-trip cost is explicit caller input and deducted per candidate. Reports include candidate coverage, win rate, gross/net bps, cumulative net bps, drawdown and regime-separated results. This is a one-interval mid-price study, not executable-fill or profitability proof.


**Historical data foundation slice:** Added a public Toobit USDT-M kline reader that resolves symbols only from live eligible contract metadata, plus Decimal-based OHLCV validation for allowlisted assets. Duplicate/out-of-order and malformed candles are rejected; gaps are reported, not filled. This establishes ingestion capability only; no real dataset is claimed as collected, and unsupported/delisted instruments fail closed.


**Historical archive slice:** Added bounded pagination for public Toobit klines, strict page progression, validated OHLCV aggregation, atomic JSONL archive writing, SHA-256 integrity, and provenance manifest with requested time range. No historical candles have been downloaded into the repository; collection requires an explicit time range and storage destination, and unsupported contract families fail closed.


**Observed historical collection (2026-12-27):** Toobit live metadata verified linear USDT-M contracts for BTC, ETH, SOL, TRX, and XAU. The six-month 15m request expected 17,569 candles per asset, but the public kline endpoint returned 3,499 consecutive candles per asset (2026-11-21 10:00 UTC through 2026-12-27 20:30 UTC), about 19.92% coverage. A direct probe of the requested oldest window (2026-06-27 onward) returned zero candles for all five symbols. These artifacts are partial only and are not accepted as a six-month walk-forward dataset. Full six-month coverage remains blocked pending a supported historical source or a separately approved supplemental data source.


**Supplemental Toobit price-series probe (2026-12-27):** Read-only readers and a repeatable GitHub Actions probe were added for the official mark-price and index-price kline endpoints. For all five verified contracts, the oldest requested 10-day window (starting 2026-06-27 UTC) returned zero rows for both series, while a recent-window control returned five rows for each series. This confirms endpoint connectivity and current data availability, but does not recover the missing six-month history. These series also have no traded volume and remain distinct from contract OHLCV. No six-month dataset acceptance is granted.

**External-source candidate:** Binance USDⓈ-M Futures exposes historical 15m klines; Binance also documents XAUUSDT as a TradFi perpetual introduced on 2026-01-05. This may provide a separate cross-venue benchmark for the requested 2026-06 to 2026-12 period, subject to a live symbol/coverage probe. It must remain tagged as Binance data and cannot be substituted for Toobit fills, volume, fees, funding, or execution-performance evidence.


**Separate Binance historical research archive (approved 2026-12-28):** Added a public read-only Binance USDⓈ-M Futures client and a forward-paginated collector for six calendar months of 15m OHLCV across BTC, ETH, SOL, TRX, and XAU. Contract selection is resolved from live `/fapi/v1/exchangeInfo` and requires `TRADING`, USDT quote/margin, and the expected contract type (`PERPETUAL` for crypto assets; `TRADIFI_PERPETUAL` for XAU). The collector uses `/fapi/v1/klines`, validates the same 12-field OHLCV structure, records internal gaps, missing candles, SHA-256, venue, market, symbol, and contract type. Archives are stored under a separate Binance path and artifact; they are not Toobit data and cannot establish Toobit execution, volume, fees, or funding. Dataset acceptance is pending the live collection run and integrity verification.


**Binance archive access adjustment (2026-12-27):** The direct public REST host `fapi.binance.com` returned HTTP 451 from the GitHub-hosted runner. The collector therefore uses the official `data.binance.vision` USD-M daily kline archives, whose access probe completed for the five mapped symbols. Each daily ZIP is SHA-256 checked against its published `.CHECKSUM` before parsing. This path does not claim live `exchangeInfo` verification; it confirms archive presence and provenance for each symbol/date only. The collection window is bounded to the last fully published UTC day because Binance documents that daily archives become available the following day. Full dataset acceptance remains pending collection and integrity review.


**Accepted separate Binance Vision research dataset (2026-12-27):** The corrected six-calendar-month UTC window ran from 2026-06-26 23:45 UTC through 2026-12-26 23:45 UTC. BTCUSDT, ETHUSDT, SOLUSDT, TRXUSDT, and XAUUSDT each contain 17,569 validated 15m candles (100% requested coverage), zero internal gaps, zero missing daily archive files, and zero archive download/checksum errors. All 184 daily ZIPs per asset passed their published SHA-256 checksum; normalized JSONL hashes were independently recomputed from the downloaded artifact and matched each manifest. Total: 87,845 candles across 920 daily archives. Artifact: `binance-vision-usdm-15m-6mo`, GitHub Actions run 9. This dataset is accepted for separately labeled Binance research only; it is not Toobit data and provides no evidence of Toobit execution quality or live instrument status.



**Separate Binance OHLCV walk-forward implementation (2026-12-28):** Added a manifest/hash/coverage-gated loader for the accepted Binance Vision dataset, a dedicated OHLCV-only neuromorphic replay path, a one-next-15m-close walk-forward evaluator, and a five-asset runner. No synthetic order book is created: liquidity evidence remains zero-confidence and fusion relies on trend/volatility channels. The runner reports independent per-asset results under explicit 0/5/10/20 bps round-trip cost sensitivity assumptions. The evaluation is research-only, excludes actual fills/spread/slippage/funding/fees/portfolio simulation, and cannot establish Toobit performance. CI and a real-data run are pending.


**Completed Binance walk-forward research run (2026-12-28):** The verified 17,569-candle datasets for BTCUSDT, ETHUSDT, SOLUSDT, TRXUSDT, and XAUUSDT were evaluated independently. Each produced 17,472 out-of-sample observations after 96-bar warmup. The fixed shadow heuristic's average gross return per candidate ranged from -0.36 to +1.00 bps; under the illustrative 5 bps round-trip cost assumption, all five assets had negative average net return per candidate (-4.00 to -5.36 bps). This is a negative research finding, not a live strategy approval. Full metrics and limitations are in [BINANCE_WALK_FORWARD.md](BINANCE_WALK_FORWARD.md); report artifact was uploaded by GitHub Actions run 6. The test suite passed 118 tests and `deploy.py` remained SAFE_BOOTSTRAP with live execution disabled.


**Signal correction and calibration phase (2026-12-28):** The candle-only signal no longer treats volatility as a bearish directional vote. It now uses bounded 1/4/16-candle momentum plus prior-window volume confirmation; volatility only reduces confidence in high-volatility regimes. A shared 36-point parameter grid is selected on the first 70% across five assets at a declared 10 bps round-trip cost, then the frozen selection and baseline are compared on the locked final 30% at 5/10/20 bps. Validation acceptance requires positive median net expectancy, at least four positive assets, and >=1% candidate coverage on every asset. Live execution remains disabled. The calibration workflow and tests are added; real-data calibration is pending.


**Calibration outcome (2026-12-28):** The 36-configuration shared search selected the baseline and failed the predeclared acceptance gate: validation median average net expectancy was -9.945 bps at 10 bps assumed round-trip cost, and 0/5 assets had positive validation expectancy. The frozen baseline was negative on every asset in the untouched final 30% at 5, 10, and 20 bps. No parameters were promoted and live/Toobit settings were not changed. See [BINANCE_SIGNAL_CALIBRATION.md](BINANCE_SIGNAL_CALIBRATION.md) and [workflow run #4](https://github.com/hamsaram19-bot/SAMER-Neuromorphic-Engine/actions/runs/52172817591).


**Multi-timeframe / candle-flow-proxy experiment (2026-12-28):** A separate frozen shadow signal now combines completed 15m/1h/4h trend context with a clearly labelled close-location × quote-turnover proxy and trade-count participation context. True aggressor-side order flow is not present in the archive and is not claimed. GitHub Actions run #3 completed with 126 tests passing and safe bootstrap successful. On 17,472 scored observations per asset, average net expectancy at 5 bps was negative for BTC (-4.654), ETH (-4.924), SOL (-5.323), TRX (-4.780), and XAU (-5.082); all were also negative at 10 and 20 bps. No-go: retain as research-only and do not promote. See [MULTIFRAME_FLOW_PROXY_RESEARCH.md](MULTIFRAME_FLOW_PROXY_RESEARCH.md).
