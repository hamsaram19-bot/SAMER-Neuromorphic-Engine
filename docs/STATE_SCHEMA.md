# Runtime State Contract — `state.json`

## 1. Purpose

`state.json` is the single authoritative compact snapshot of the bot's operational memory. It is not a market-data archive or a replacement for Toobit's order/fill history. Exchange state is authoritative for balances, fills, positions, and active orders.

The file is created by the runtime/deploy preflight. It is not committed with real account data. A sanitized example may be committed later as `state.example.json`.

## 2. Rules

- UTF-8 JSON, compact serialization, schema-versioned.
- One writer process; enforce a process lock to prevent concurrent writers.
- Atomic update: write temporary sibling file, flush/fsync where supported, validate, then atomic rename.
- Maintain a monotonically increasing state sequence and update timestamp.
- Validate schema, types, finite numeric values, bounds, and checksum/integrity metadata on load.
- Keep arrays/maps capped. Do not persist candles, raw order books, verbose logs, or unbounded trade history.
- Never store API keys, API secrets, signatures, access tokens, or personally identifying account data.
- Never reset risk counters after a parse error. Corrupt/unknown state means observe-only recovery and operator-visible alert.
- Keep a last-known-good backup file only if required for atomic recovery; the canonical runtime state remains `state.json`. This backup is a recovery artifact, not a second source of truth.

## 3. Proposed top-level shape

```json
{
  "schema_version": 1,
  "sequence": 0,
  "updated_at": "2026-01-01T00:00:00Z",
  "mode": "OBSERVE",
  "integrity": {
    "algorithm": "sha256",
    "digest": "..."
  },
  "runtime": {
    "boot_id": "...",
    "last_market_event_at": null,
    "last_private_event_at": null,
    "last_reconcile_at": null,
    "health": "DEGRADED"
  },
  "universe": {
    "BTC": {"symbol": null, "verified_at": null, "enabled": false},
    "ETH": {"symbol": null, "verified_at": null, "enabled": false},
    "SOL": {"symbol": null, "verified_at": null, "enabled": false},
    "XAU": {"symbol": null, "verified_at": null, "enabled": false},
    "TRX": {"symbol": null, "verified_at": null, "enabled": false}
  },
  "neuromorphic": {
    "weights_version": 1,
    "traces": {},
    "actor": {"parameters": {}, "update_count": 0, "mode": "SHADOW"},
    "critic": {"parameters": {}, "update_count": 0, "mode": "SHADOW"}
  },
  "risk": {
    "equity_snapshot": null,
    "peak_equity": null,
    "drawdown": 0.0,
    "open_risk": 0.0,
    "aggregate_exposure": {},
    "kill_switch": true
  },
  "orders": {
    "pending_client_ids": [],
    "recent_order_refs": []
  },
  "positions": {
    "exchange_snapshot_at": null,
    "items": {}
  },
  "learning": {
    "last_evaluated_trade_id": null,
    "recent_outcomes": [],
    "promoted_model_version": null
  },
  "events": {
    "recent": []
  }
}
```

This is a schema sketch. Exact required fields, numeric bounds, enums, and migration behavior must be implemented and tested before any live mode exists. Defaults are deliberately non-trading: mode OBSERVE and kill switch true.

## 4. What may be stored

- Current operational mode and boot/reconciliation timestamps.
- Verified symbol mapping and metadata version/time, not arbitrary symbols.
- Bounded evidence traces and bounded model parameters.
- Risk counters needed to prevent reset-based circumvention.
- Minimal exchange order/position references needed for reconciliation.
- Capped recent outcomes/reason codes for learning diagnostics.
- Last processed event IDs / sequence cursors where supported.

## 5. What must not be stored

- API credentials, signatures, authorization headers, tokens.
- Full account identifiers or unnecessary personal data.
- Raw historical candles/order books.
- Unbounded logs or complete exchange history.
- Derived claims that override exchange truth, such as a locally assumed fill or protective order.

## 6. Recovery and migration

1. Acquire exclusive process lock.
2. Read and parse JSON; validate schema version and integrity.
3. If valid and supported, migrate deterministically to the current schema, preserving risk counters and unresolved order references.
4. If invalid, truncated, future-version, or inconsistent: enter OBSERVE, set kill switch, raise alert, and require exchange reconciliation plus operator review.
5. Never infer that positions are flat from missing local state.
6. Reconcile all open orders, conditional orders, fills, and positions from Toobit before any new entry.
7. Save a validated snapshot atomically.

## 7. Size and retention

Provisional limits (to be tuned from measured tests):
- recent events: at most 200;
- recent outcomes: at most 100;
- recent order references: at most 100;
- trace channels: fixed finite set per approved symbol;
- serialized state target: below 256 KiB.

If state grows beyond its budget, prune only explicitly bounded diagnostic history. Never prune unresolved orders, current positions, risk counters, or safety state.

## 8. Integrity limitations

A SHA-256 digest detects accidental corruption but does not authenticate state against a malicious writer if the writer can also rewrite the digest. File permissions, process isolation, deployment controls, and optionally an HMAC key held outside the state file are required for tamper resistance. Any HMAC secret remains in the secret store, never in JSON.

## 9. Acceptance tests

- fresh boot creates safe OBSERVE state;
- valid restart preserves sequence, drawdown, kill switch, unresolved order IDs, and model version;
- truncated JSON, invalid digest, unsupported version, NaN/Infinity, or impossible values block live mode;
- concurrent writer is rejected;
- interrupted write leaves either old or new valid state, never a partial canonical file;
- migration preserves risk and open-order references;
- no secret string appears in serialized state or logs;
- size caps are enforced without deleting safety-critical fields.
