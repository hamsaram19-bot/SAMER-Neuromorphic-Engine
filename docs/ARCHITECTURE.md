# System Architecture

## 1. Design goals

SAMER is a compact, event-driven futures system with clear separation between observation, inference, risk authorization, exchange execution, and reconciliation. The design prioritizes bounded memory, deterministic behavior, recoverability, and explainable decisions over model size.

“Neuromorphic-inspired” means:
- events update short-lived and long-lived evidence traces;
- evidence decays with time rather than remaining permanently influential;
- specialist feature channels contribute bounded signals;
- an adaptive policy learns from outcomes under strict parameter limits;
- decisions are emitted only at explicit phase gates.

It does **not** mean that a neural network is assumed to be profitable, or that a model can bypass hard rules.

## 2. System context

**External systems**
- Toobit REST API: instrument metadata, account/position/order reads, order submission, conditional protection, fills, and reconciliation.
- Toobit WebSocket: market streams and, where available, private account/order streams.
- Deployment platform: process lifecycle, environment secrets, logs, health checks, and resource limits.

**Internal trust boundaries**
- Market-data and model outputs are untrusted observations.
- Risk authorization is a separate deterministic boundary.
- Execution is the only module allowed to sign and submit private exchange requests.
- Persistence stores operational state, never secrets.
- Reporting is read-only and cannot issue orders.

## 3. Proposed repository layout

```text
.
├── README.md
├── pyproject.toml                 # added during implementation phase
├── deploy.py                      # safe preflight/boot checks; no implicit live enablement
├── state.json                     # created at runtime; never committed with account data
├── .gitignore
├── .env.example                   # names and placeholders only; no secrets
├── src/
│   └── samer/
│       ├── __init__.py
│       ├── app.py                 # lifecycle and orchestration
│       ├── config.py              # typed config + env validation
│       ├── domain/
│       │   ├── models.py          # typed events, signals, orders, positions
│       │   └── enums.py
│       ├── exchange/
│       │   ├── toobit_rest.py     # signed REST client and rate limiter
│       │   ├── toobit_ws.py       # reconnecting stream client
│       │   ├── instruments.py     # contract metadata and symbol allowlist
│       │   └── adapter.py         # normalized exchange interface
│       ├── market/
│       │   ├── feed.py            # validated market events
│       │   ├── features.py        # compact feature extraction
│       │   └── regime.py          # regime and volatility classification
│       ├── neuromorphic/
│       │   ├── traces.py          # decaying evidence traces
│       │   ├── specialists.py     # independent evidence channels
│       │   ├── fusion.py          # weighted evidence/confidence
│       │   ├── actor_critic.py    # bounded learning policy
│       │   └── phase_gate.py      # observation → candidate → authorized
│       ├── risk/
│       │   ├── sizing.py          # stop-distance and contract-aware sizing
│       │   ├── portfolio.py       # drawdown and aggregate exposure
│       │   ├── costs.py           # fees/funding/slippage guard
│       │   └── protection.py      # SL/TP capability and protection checks
│       ├── execution/
│       │   ├── orders.py          # idempotent order lifecycle
│       │   ├── positions.py       # position manager and staged exits
│       │   ├── reversal.py        # controlled close-then-reverse logic
│       │   └── kill_switch.py
│       ├── persistence/
│       │   ├── state_store.py     # atomic versioned state.json operations
│       │   └── migrations.py
│       ├── reporting/
│       │   ├── exchange_sync.py   # read-only exchange truth
│       │   └── reports.py         # realized PnL, fees, funding, reasons
│       └── monitoring/
│           ├── health.py
│           ├── silence.py         # Silence-as-Signal watchdog
│           └── audit.py           # redacted structured events
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── fixtures/
│   └── safety/
└── docs/
    ├── ARCHITECTURE.md
    ├── SAFETY.md
    ├── STATE_SCHEMA.md
    └── ROADMAP.md
```

This is a target layout, not a claim that these modules already exist. Implementation may simplify files while preserving the boundaries.

## 4. Runtime event flow

1. **Boot preflight** validates configuration, resource budget, state version/integrity, clock, and required environment variables. It starts in observe-only mode.
2. **Instrument discovery** fetches Toobit contract metadata. Only exact, supported contracts mapped to the five approved asset families enter the active universe. Metadata is refreshed and cached with a bounded age.
3. **Market ingestion** receives REST snapshots and WebSocket events. Sequence gaps, stale timestamps, invalid prices, or reconnect uncertainty mark a feed unhealthy.
4. **Feature extraction** derives normalized price/volume, volatility, trend, liquidity, correlation, and market-regime evidence. All features carry timestamps and validity.
5. **Neuromorphic evidence** updates decaying traces, specialist scores, and confidence. Missing evidence is not silently treated as neutral certainty.
6. **Candidate generation** emits a directional candidate and proposed stop/target levels, with reasons and expiry.
7. **Risk authorization** validates portfolio drawdown, aggregate directional exposure, per-symbol limits, leverage, contract size, margin, minimum notional, expected fees/funding/slippage, and protection feasibility. It may reduce size or reject the candidate.
8. **Execution preflight** rechecks account state, symbol metadata, price freshness, available margin, idempotency key, and exchange protection capabilities immediately before submission.
9. **Protected entry** submits only through a verified Toobit-supported path that attaches or atomically establishes SL and TP with the entry. If the exchange API cannot provide the required protection semantics, no new position is opened.
10. **Reconciliation** confirms order status, actual fills, resulting position, and active protective orders from exchange truth. Any mismatch triggers a halt to new entries and a repair/emergency-management path.
11. **Position management** monitors protection, break-even after costs, staged profit taking, reversal conditions, and exchange-side position changes.
12. **Learning and reporting** evaluate closed outcomes, update bounded shadow parameters, and produce reports from exchange fills/fees/funding rather than model estimates.

## 5. Neuromorphic-inspired decision model

### Evidence channels

The initial specialist channels are deliberately small and interpretable:
- trend / momentum;
- volume and order-flow proxy (only when trustworthy feed fields exist);
- volatility and regime;
- liquidity / spread;
- cross-asset correlation;
- structure / mean-reversion context.

Each channel emits: `value`, `confidence`, `observed_at`, `valid_until`, and `reason_codes`.

### Decaying traces

For channel (i), a trace may be updated as:

`trace_i(t) = decay_i(Δt) × trace_i(t-1) + bounded_input_i(t)`

The decay function and bounds are configuration-controlled and tested. Invalid or stale input cannot increase confidence.

### Fusion and confidence

The fusion layer combines only valid evidence, tracks disagreement, and emits a score plus calibrated confidence. Confidence is not a probability unless calibration testing demonstrates that interpretation. Thresholds are evaluated out-of-sample and by regime.

### Phase gating

- **OBSERVE:** data collection only.
- **CANDIDATE:** a signal exists, but no order permission.
- **RISK_CHECKED:** deterministic risk checks passed.
- **EXECUTION_READY:** exchange and protection preflight passed.
- **LIVE_AUTHORIZED:** explicit live mode and operator authorization are present.
- **RECONCILING:** waiting for authoritative exchange confirmation.

A transition may move backward or to HALTED at any time. No model output can skip a phase.

### Actor-Critic learning

Actor-Critic is an optional bounded policy layer, not a free-form order generator:
- updates initially run in shadow mode;
- policy actions are limited to candidate ranking and bounded parameter adjustments;
- critic updates use realized, cost-adjusted outcomes and delayed funding/fee data;
- weights, learning rate, action range, and state decay have hard bounds;
- updates are versioned and reversible;
- no online exploration can violate risk limits or create a trade;
- promotion requires walk-forward, out-of-sample, regime-separated, and paper/shadow acceptance tests.

## 6. Risk and portfolio control

Risk is portfolio-aware rather than margin-only. The risk engine computes:
- per-trade loss budget from equity and risk policy;
- contract-aware quantity from stop distance, tick/lot rules, and contract multiplier;
- total open risk and correlated exposure;
- directional concentration across the five asset families;
- current and peak-to-trough drawdown;
- estimated fees, funding, spread, and slippage;
- available margin and leverage ceilings.

A minimum-order constraint must never force the system to exceed the risk budget. If the smallest valid exchange quantity is too risky, reject the trade.

## 7. Execution and position lifecycle

The execution adapter owns all private signed calls. Each order has a unique client identifier and explicit lifecycle state. Retries are safe only when idempotency and exchange reconciliation prove they cannot duplicate exposure.

Reversal is a state machine, not a simultaneous blind flip:
1. verify reversal evidence and risk;
2. cancel or reconcile conflicting orders;
3. close/reduce existing exposure;
4. confirm actual flat/reduced state;
5. re-evaluate new direction and risk from fresh data;
6. submit a new protected entry only after all gates pass.

Position management includes protection verification, break-even after estimated/real costs, staged take-profit, trailing rules if supported, and emergency close logic. Exchange-native protective orders are authoritative.

## 8. Persistence and memory

`state.json` is a compact, versioned snapshot, not an unbounded trade database. It stores only operationally necessary state: schema version, sequence, last processed event IDs, bounded traces/weights, current risk counters, known order/position references, and a capped recent-event ring. Secrets, raw market history, and unbounded logs are excluded.

Writes use a temporary file, fsync where supported, atomic rename, and integrity validation. Corrupt or incompatible state triggers safe recovery in observe-only mode; it must not silently reset risk counters and resume trading. See [STATE_SCHEMA.md](STATE_SCHEMA.md).

## 9. Reliability and observability

- REST calls use endpoint-specific rate budgets, bounded retries, jitter, and circuit breakers.
- WebSocket reconnect uses backoff and requires a fresh snapshot / sequence validation before the feed is trusted again.
- Silence-as-Signal watches expected event cadence, private stream silence, missed heartbeats, and stalled processing.
- Logs are structured, redacted, bounded, and never contain secrets or full signed URLs.
- Health is split into process health, market-feed health, exchange-auth health, reconciliation health, and protection health.
- Resource monitoring records RSS/peak memory and fails preflight when the configured ceiling is exceeded.

## 10. Resource budget

The 500 MiB ceiling is a hard upper bound, not a target to consume. Initial engineering budget:
- application + Python runtime: 100 MiB target;
- bounded event buffers and features: 60 MiB;
- model state and caches: 40 MiB;
- network/client overhead: 40 MiB;
- safety reserve: 100 MiB;
- remaining headroom: 160 MiB.

These are planning allocations, not measured facts. CI and deployment tests must measure actual peak RSS under reconnect, burst, and reconciliation scenarios. No heavyweight ML framework is allowed without a measured justification and explicit review.

## 11. Unresolved exchange-specific facts

Before coding the live adapter, verify from current Toobit documentation and authenticated/non-sensitive account capability checks:
- exact USDT-M contract identifiers for all five asset families, especially XAU;
- whether each contract supports the intended attached/atomic TP and SL semantics;
- conditional-order trigger source and reduce-only/close-position semantics;
- quantity precision, minimum quantity/notional, contract multiplier, tick size, leverage tiers, and rate limits;
- private WebSocket coverage and reconciliation behavior;
- hedge/one-way mode behavior and position-side requirements.

Until verified, the corresponding capability is marked unsupported and live entry is blocked.
