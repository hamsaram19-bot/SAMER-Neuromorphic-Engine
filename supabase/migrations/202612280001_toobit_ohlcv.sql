-- Persistent, append-only public market data. No exchange credentials or orders.
create table if not exists public.toobit_ohlcv (
    asset text not null check (asset in ('BTC', 'ETH', 'SOL', 'TRX', 'XAU')),
    symbol text not null,
    interval text not null check (interval = '15m'),
    open_time_ms bigint not null check (open_time_ms >= 0),
    open numeric(38, 18) not null check (open > 0),
    high numeric(38, 18) not null check (high > 0),
    low numeric(38, 18) not null check (low > 0),
    close numeric(38, 18) not null check (close > 0),
    volume numeric(38, 18) not null check (volume >= 0),
    quote_volume numeric(38, 18),
    trades bigint,
    fetched_at timestamptz not null default now(),
    constraint toobit_ohlcv_pk primary key (asset, interval, open_time_ms),
    constraint toobit_ohlcv_ohlc_bounds check (
        high >= greatest(open, close, low) and low <= least(open, close, high)
    ),
    constraint toobit_ohlcv_nonnegative_metrics check (
        (quote_volume is null or quote_volume >= 0) and (trades is null or trades >= 0)
    )
);

create index if not exists toobit_ohlcv_asset_time_idx
    on public.toobit_ohlcv (asset, open_time_ms desc);

alter table public.toobit_ohlcv enable row level security;

-- The collector uses the server-side service_role only. Remove default client grants.
revoke all on table public.toobit_ohlcv from anon, authenticated;

-- Writes are made by the GitHub Actions service-role secret. No anonymous
-- read/write policy is created; service_role bypasses RLS by design.
grant select, insert, update on public.toobit_ohlcv to service_role;
