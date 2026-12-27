# Safety, Risk, and Execution Contract

This document is normative. Implementation must satisfy it; strategy quality never overrides it.

## 1. Modes

- `DISABLED`: no exchange interaction beyond static configuration.
- `OBSERVE`: public market data and diagnostics; no private trading actions.
- `SHADOW`: generate candidates and simulate decisions; no order submission.
- `PAPER`: simulated execution with explicit simulated balances; never represented as live.
- `LIVE_ARMED`: authenticated reads and preflight; entries remain blocked until explicit operator authorization and all gates pass.
- `LIVE`: order submission enabled only after a separate, explicit, auditable authorization.

A restart, deployment, missing variable, failed preflight, or state migration must never silently promote the mode.

## 2. Credential and API security

- API key/secret are supplied only through deployment secret variables.
- Never commit secrets, paste them into docs, write them to `state.json`, or log them.
- Use the minimum Toobit permissions needed. Withdrawal permission is never required.
- Prefer IP allowlisting where deployment egress is stable and the exchange supports it.
- Sign requests in one isolated adapter; redact authorization headers, signatures, and sensitive query parameters.
- Enforce TLS certificate validation and bounded request timeouts.
- Validate server time / clock drift before signed requests.
- Rate-limit per endpoint and honor exchange throttling responses.
- Treat all exchange payloads as untrusted input and validate types, ranges, and symbol identity.

## 3. Universe and contract validation

Only the approved asset families BTC, ETH, SOL, XAU, and TRX may be considered. The family-to-contract mapping must come from verified Toobit instrument metadata, not hardcoded guesses.

At boot and before entry, validate:
- contract is active and is a supported USDT-M futures instrument;
- quote/settlement asset and contract type match the configured scope;
- quantity step, minimum quantity/notional, price tick, multiplier, and leverage tiers are present and valid;
- the instrument maps unambiguously to one allowed asset family.

Unknown, delisted, paused, ambiguous, or unsupported contracts are disabled. If XAU or any other family is unavailable on Toobit Futures, report it as unavailable; do not substitute another product.

## 4. Market data validity

New entries are blocked if:
- market data is stale beyond a symbol/timeframe-specific limit;
- WebSocket sequence gaps or reconnects have not been repaired by a fresh snapshot;
- timestamps are invalid or clock drift exceeds policy;
- price, size, spread, or volume fields are missing, non-finite, or outside sanity bounds;
- required feature channels are invalid or confidence is not calibrated/adequate.

No signal may use future data, look-ahead data, or stale cached data as if it were current.

## 5. Position protection: hard precondition

Every new entry requires a verified stop-loss and take-profit plan. The exact trigger prices, direction, quantity semantics, trigger source, and reduce-only/close-position semantics must be validated against current Toobit contract rules.

**No naked entry is allowed.** The entry path must use an exchange-verified mechanism that attaches or atomically establishes both protections with the entry. A local intention to submit protection immediately after an unprotected market order is not sufficient.

If Toobit cannot guarantee the required protection semantics for a given contract or order type:
- block that entry;
- emit a clear reason code;
- keep managing existing positions safely;
- do not pretend a local software stop is equivalent to exchange-side protection.

After entry, reconcile the actual fill and both active protective orders. If protection is missing, rejected, wrong-side, wrong-size, or not reduce-only as required, block new entries and invoke the pretested emergency policy. Never blindly place duplicate protection orders.

## 6. Sizing and minimum order rules

Quantity is derived from the allowed loss budget and stop distance, then adjusted for contract multiplier, tick/lot increments, and exchange precision. All rounding must be conservative.

A trade is rejected if:
- minimum quantity/notional exceeds the risk budget;
- leverage exceeds the verified symbol/account tier;
- required margin plus buffer is unavailable;
- total open risk or aggregate exposure would breach limits;
- fees, expected funding, spread, and slippage make the expected payoff unacceptable.

Minimum exchange size is a constraint, not a reason to increase risk. No “force minimum order” behavior.

## 7. Portfolio risk

Hard controls include:
- per-trade maximum risk;
- per-symbol and total open-risk ceilings;
- aggregate directional exposure;
- correlation/concentration limits across asset families;
- daily loss and peak-to-trough drawdown thresholds;
- margin utilization and liquidation-distance buffers;
- maximum simultaneous positions and order count;
- volatility/regime risk scaling;
- global kill switch.

Limits are explicit, versioned configuration with safe defaults. A missing limit is an error, not infinity. Strategy or Actor-Critic components cannot change hard limits.

## 8. Costs and profit protection

The cost guard must account for:
- entry and exit taker/maker fees as applicable;
- funding paid/received and next funding uncertainty;
- spread and expected slippage;
- contract multiplier and precision.

Break-even and staged profit-taking decisions must use net-of-cost estimates, not raw price movement. Reports must distinguish realized PnL, unrealized PnL, fees, funding, and estimated costs. Estimates must be labeled as estimates.

## 9. Order idempotency and retries

- Every logical order has a stable client order ID.
- Before retrying an ambiguous submission, query exchange order/fill/position state and reconcile.
- Never retry blindly after timeout or connection loss.
- Cancel/replace is a state transition with confirmation, not a fire-and-forget call.
- Reduce-only/close semantics are verified for every exit path.
- Reversal closes/reconciles existing exposure before considering the opposite entry.

## 10. Kill switch and degraded states

Any of the following halts new entries: operator stop, stale feed, private stream failure, failed reconciliation, protection uncertainty, state corruption, excessive drawdown, risk limit breach, rate-limit ban, clock error, or resource ceiling breach.

The kill switch does not mean abandoning open positions. The system continues safe read/reconcile/position-protection actions when possible. If the exchange is unreachable, it must clearly report that it cannot verify or repair protection.

## 11. Learning constraints

- Learning updates are bounded and versioned.
- Shadow updates cannot directly affect live execution.
- Promotion requires out-of-sample and walk-forward evidence, transaction-cost accounting, drawdown analysis, and rollback capability.
- Reward uses realized, cost-adjusted results and is not based solely on win rate.
- No online exploration can exceed risk limits, alter hard controls, or bypass operator mode.

## 12. Audit and privacy

Every candidate, rejection, authorization, order transition, fill, protection change, kill-switch event, and learning promotion receives a structured reason code and timestamp. Logs must be useful without exposing credentials or sensitive account data. Never claim an order filled until confirmed by exchange response/reconciliation.

## 13. Required reason-code examples

- `SYMBOL_NOT_ALLOWED`
- `INSTRUMENT_UNVERIFIED`
- `MARKET_DATA_STALE`
- `WS_SEQUENCE_GAP`
- `FEATURES_INSUFFICIENT`
- `CONFIDENCE_TOO_LOW`
- `MIN_SIZE_EXCEEDS_RISK`
- `LEVERAGE_LIMIT`
- `MARGIN_BUFFER_INSUFFICIENT`
- `PORTFOLIO_RISK_LIMIT`
- `COST_GUARD_REJECTED`
- `PROTECTION_UNSUPPORTED`
- `PROTECTION_NOT_CONFIRMED`
- `ORDER_STATE_AMBIGUOUS`
- `RECONCILIATION_FAILED`
- `KILL_SWITCH_ACTIVE`
- `STATE_INVALID`
- `RESOURCE_LIMIT_EXCEEDED`
