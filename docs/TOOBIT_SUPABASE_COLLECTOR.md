# Toobit OHLCV collector: GitHub Actions + Supabase

This is a public-market-data-only collector. It does not read exchange API
credentials, submit orders, or call any private Toobit endpoint.

## Data contract

- Assets: BTC, ETH, SOL, TRX, XAU, only when Toobit live contract metadata
  confirms an active linear USDT-M contract.
- Interval: 15 minutes.
- Bootstrap target: 5,760 candles per asset (60 days).
- Updates: every 15 minutes through GitHub Actions.
- Persistence: Supabase Postgres table `public.toobit_ohlcv`.
- Primary key: asset + interval + candle open timestamp; repeated runs are
  idempotent upserts.
- Missing candles are never synthesized. Exchange history retention limits,
  gaps, and incomplete catch-up ranges fail closed and appear in the workflow
  log. A shorter contiguous history is reported as retention-limited.
- The collector reads the latest stored timestamp from Supabase on every run,
  so it does not depend on ephemeral GitHub runner disk.

## One-time setup

1. Create a Supabase project on the Free plan.
2. Open SQL Editor and run
   `supabase/migrations/202612280001_toobit_ohlcv.sql`.
3. In Project Settings -> API, copy the Project URL and the `service_role`
   key. Treat the service-role key as a password; never commit it or paste it
   into chat.
4. In GitHub repository Settings -> Secrets and variables -> Actions, create:
   - `SUPABASE_URL`: the Supabase Project URL.
   - `SUPABASE_SERVICE_ROLE_KEY`: the service-role key.
5. Run the `collect-toobit-supabase` workflow manually once from the Actions
   tab. Verify successful upserts and inspect row counts in Supabase Table
   Editor or SQL Editor.

## Scheduling and limits

GitHub scheduled workflows run on the default branch and may be delayed during
high load. The 15-minute cron is best-effort, not a real-time guarantee. The
workflow can also be started manually. GitHub's free Actions allowance depends
on repository visibility and account usage; this repository is public, so
standard GitHub-hosted runners for public repositories are free.

Supabase Free has project, storage, and inactivity limits that can change.
Free projects may pause after a period of inactivity; verify current Supabase
plan limits before relying on it as unattended production storage. No paid
upgrade is assumed or authorized by this setup.

## Safety

The only exchange data source is Toobit's public market-data API. The only
Supabase credential is a GitHub Actions secret. Workflow logs intentionally
omit credentials. No live trading, private exchange endpoints, or order
submission are part of this collector.
