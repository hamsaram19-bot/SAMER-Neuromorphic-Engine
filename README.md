# SAMER Neuromorphic Engine

A compact, safety-first trading system for **Toobit USDT-M Futures**, designed from a clean slate.

> **Current status: Phase 4 shadow evaluation foundation implemented; six-month Binance research data is accepted; the first OHLCV walk-forward showed negative net expectancy under the illustrative 5 bps cost scenario. The multi-horizon momentum + volume-confirmation correction and locked 70/30 calibration are complete. Calibration failed: validation median net expectancy was -9.945 bps at a 10 bps assumed cost, and the untouched holdout was negative on all five assets. No model was promoted. Live execution remains disabled.** The repository includes validated runtime/state foundations, Toobit read-only REST/WebSocket connectivity, feed health/reconnect controls, snapshot order-book storage, deterministic market features, specialist evidence fusion, prefix-safe replay, and chronological walk-forward reporting. No real-market profitability claim is made. Live order submission is not implemented or enabled.

## Mission

Build an event-driven, neuromorphic-inspired decision engine that observes a strictly limited market universe, evaluates evidence, manages bounded internal learning state, and submits an order only when exchange constraints and independent risk/protection gates all pass.

The system is not intended to imitate biological intelligence literally or require neuromorphic hardware. “Neuromorphic” describes its event-driven state, decaying evidence traces, adaptive weights, and bounded feedback dynamics.

## Hard scope

- Venue: Toobit USDT-M Futures only.
- Allowed asset families: **BTC, ETH, SOL, XAU, TRX**. Exact contract symbols must be discovered and verified against Toobit's live instrument metadata. An asset family is not permission to invent a symbol; unsupported or ambiguous contracts remain disabled.
- Runtime budget: total service memory must remain below **500 MiB**, including dependencies and runtime overhead. The implementation target will be lower and measured in CI/runtime.
- Runtime state: one compact, versioned `state.json` is the authoritative persistent state. Secrets and credentials never enter it.
- Credentials: environment variables / deployment secret store only; never source code, committed config, logs, exception text, or state.
- Execution: live order placement remains disabled until all required implementation, test, account-permission, and operator-approval gates are satisfied.

## Safety invariants

1. **Fail closed.** Missing/stale market data, unknown instrument metadata, API ambiguity, state corruption, clock drift, or failed reconciliation blocks new entries.
2. **Protection before exposure.** A new position may be opened only if the exchange's verified order path can establish the required stop-loss and take-profit protection as part of the entry transaction. If Toobit cannot guarantee this for a contract/order type, that entry is not allowed. Never assume that a local stop is equivalent to an exchange-hosted stop.
3. **Risk is independent.** The risk gate has final authority over size and permission to enter. Strategy and learning agents cannot override it.
4. **No unsafe learning exploration.** Online learning may update bounded shadow parameters, but cannot explore by placing unapproved or oversized live trades.
5. **Reconcile before acting.** Exchange positions, open orders, conditional orders, fills, and local state must be reconciled before new exposure is considered.
6. **No hidden fallback.** No paper-to-live fallback, no silent symbol substitution, and no retry that can duplicate an order without idempotency/reconciliation.
7. **Kill switch wins.** A global stop blocks all new entries; position protection and emergency management continue where safely possible.

## Architecture and implementation plan

- [Architecture](docs/ARCHITECTURE.md) — components, event flow, deployment boundaries.
- [Safety and risk contract](docs/SAFETY.md) — non-negotiable execution and risk rules.
- [State contract](docs/STATE_SCHEMA.md) — compact `state.json` format and recovery rules.
- [Roadmap and acceptance gates](docs/ROADMAP.md) — phase-by-phase build and verification plan.

## Phase 2 quick start

Python 3.11+:

```bash
python -m pip install -e ".[dev,ws]"
python deploy.py
python -m pytest
```

Copy `.env.example` into a private environment configuration only for local development. Never commit real secrets. The bootstrap creates `state.json` if absent and keeps the kill switch enabled. It never submits orders.

## Phase 2 runtime layout

- `samer/config.py`: validated environment settings.
- `samer/state_store.py`: atomic, versioned JSON state persistence.
- `samer/exchange/base.py`: asynchronous exchange adapter contract.
- `samer/exchange/toobit.py`: read-only signed REST client and live contract metadata validation.
- `samer/exchange/toobit_ws.py`: optional public market WebSocket stream with health, reconnect, and snapshot lifecycle controls.
- `samer/exchange/order_book_metrics.py`: read-only depth/spread/liquidity diagnostics.
- `samer/market/`: deterministic price/liquidity features and regime labels (shadow only).
- `samer/neuromorphic/`: bounded decaying evidence traces (shadow only).
- `docs/TOOBIT_INTEGRATION.md`: verified API paths and safety boundary.
- `deploy.py`: safe preflight; live execution is hard-disabled.
- `tests/`: initial configuration and persistence tests.

## Development principles

- Python implementation is the initial default, using the standard library wherever practical; add a dependency only with a documented need, size impact, maintenance status, and security review.
- Keep exchange I/O, strategy, risk, execution, persistence, and reporting independently testable.
- Use deterministic unit tests, recorded market-data fixtures, simulated exchange adapters, and fault-injection tests before any live order test.
- Never claim an integration is live based only on configuration presence. Verify authenticated read access, instrument metadata, order capabilities, reconciliation, and actual exchange responses separately.
- No live deployment or order submission is part of Phase 1.

## License and operational note

Trading futures involves substantial risk. This repository is engineering software, not a promise of profitability. Live operation requires explicit operator authorization and ongoing monitoring.


Historical-data foundation: public Toobit USDT-M kline retrieval is metadata-gated to currently eligible BTC/ETH/SOL/XAU/TRX contracts; OHLCV validation uses Decimal arithmetic, rejects malformed or non-chronological candles, and reports gaps without filling them. This is ingestion capability, not evidence that real historical data has been collected or that the strategy is profitable.


## Historical research data status

- Toobit six-month 15m archive: partial, not accepted for six-month evaluation.
- Binance USDⓈ-M 15m archive: complete for BTC, ETH, SOL, TRX, and XAU; 17,569 candles per symbol, 100% coverage, no gaps. This is a separate research dataset, not Toobit data.
- Archive checksums and normalized JSONL SHA-256 manifests were independently verified.
- The first OHLCV walk-forward baseline is complete and showed negative average net expectancy under an illustrative 5 bps round-trip cost assumption.
- The OHLCV shadow signal uses multi-horizon momentum with volume confirmation; volatility is a risk modifier, not a directional bearish vote.
- The 36-configuration shared search retained the baseline and failed its acceptance gate; the final 30% holdout was negative on all five assets at 5/10/20 bps assumptions. No model or live settings were promoted.

See [Binance historical data](docs/BINANCE_HISTORICAL_DATA.md), [baseline Walk-Forward results](docs/BINANCE_WALK_FORWARD.md), [signal calibration protocol](docs/BINANCE_SIGNAL_CALIBRATION.md), and the `scripts/calibrate_binance_signal.py` runner.

## Targeted Toobit shadow diagnostics

The read-only Toobit shadow workflow additionally evaluates predeclared walk-forward sensitivity variants for TRX and XAU (volume-confirmation and candidate-score thresholds) at 2/5 bps assumptions. It reports fold stability and candidate coverage without selecting or promoting a configuration. See [targeted diagnostics](docs/TOOBIT_TARGETED_DIAGNOSTICS.md) and the [prospective holdout protocol](docs/PROSPECTIVE_SHADOW_HOLDOUT_PROTOCOL.md). The report also audits whether candidate-score thresholds actually change candidate counts. No orders or database writes occur.
