# Toobit Account-Specific Fee and Fill Audit

## Scope and safety

This is a read-only account audit for the active linear USDT-M TRX and XAU contracts. It calls only authenticated HTTP GET endpoints:
- `GET /api/v1/futures/commissionRate` for account-specific opening/closing maker/taker rates.
- `GET /api/v2/futures/user-trades` for actual matched fills, commissions, maker/taker classification and realized PnL.

No order, cancel, amend, leverage, margin, transfer, or other write endpoint is implemented or called. The report does not print API credentials, raw fill IDs, account IDs, or raw API responses. It does not write to Supabase, modify the prospective holdout, change production settings, or promote a model.

Official API documentation:
- [Toobit USDT-M Account & Trades](https://api-docs.toobit.com/api/usdt-m-account-and-trading)
- [Toobit Account & Trades v2 — User trades](https://api-docs.toobit.com/api/usdt-m-api-v2)

## Credentials

The runner expects the existing API key and secret to be supplied by a secret manager as:
- `TOOBIT_API_KEY`
- `TOOBIT_API_SECRET`

Do not paste credentials into chat, source code, workflow YAML, logs, or PR comments. Use the existing secret store only after confirming the key has read-only account/trade-history permissions. The code does not request or enable permissions.

## Window and completeness

The script audits the trailing 30 days for TRX and XAU. Each API request is capped at Toobit's documented maximum of 1,000 fills. The runner advances through the documented `fromId` trade-ID cursor, deduplicates IDs, requires valid IDs, and stops only after a short page. It fails closed if the cursor does not advance or the 100-page safety ceiling is reached. The Toobit endpoint documentation lists `fromId` / `toId` but does not fully specify cursor inclusivity or ordering; the account run must validate that the returned IDs progress monotonically before its output is treated as complete. Exchange history-retention limits remain separate from page completeness.

The script reports:
- account-specific opening/closing maker/taker fee rates, in raw rate and basis points;
- fill count, maker/taker count and traded notional;
- commissions paid in USDT, maker rebates, and realized PnL from the returned fill rows;
- effective commission basis points from the fill notional;
- counts of fills whose commission asset is not USDT.

Non-USDT commission assets are counted but not converted. Realized PnL is the sum of the exchange's per-fill `realizedPnl` field and is not a full account equity reconciliation. Funding payments, transfers, insurance/liquidation adjustments and other balance flows require a separate account-ledger audit. Funding payments, transfers, insurance/liquidation adjustments and other balance flows require a separate account-ledger audit.

## Running

**Important:** this repository is public. Do not execute this script in GitHub Actions or another runner whose logs are public/shared, because even aggregate account financial metrics are private. Run only in a private, access-controlled runner (for example, a private Railway job or a trusted local environment) with logs restricted to the account owner. Do not add Toobit credentials as GitHub Actions secrets for a public workflow.

Run from the repository root in an isolated private environment with the two secrets provided through its secret manager:

```bash
python scripts/audit_toobit_account_fees_fills.py
```

The program exits non-zero if either symbol fails. Missing credentials produce a clear message without printing or requesting their values.
