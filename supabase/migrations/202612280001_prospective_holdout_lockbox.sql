create table if not exists public.toobit_shadow_holdout_manifest (
  singleton boolean primary key default true check (singleton),
  freeze_commit_sha text not null,
  config_sha256 text not null,
  started_at timestamptz not null,
  start_open_time_ms bigint not null,
  assets text[] not null check (assets = array['TRX','XAU']::text[]),
  interval text not null check (interval = '15m'),
  minimum_candles integer not null check (minimum_candles = 672),
  created_at timestamptz not null default now()
);

create table if not exists public.toobit_shadow_holdout_candles (
  asset text not null check (asset in ('TRX','XAU')),
  symbol text not null,
  interval text not null check (interval = '15m'),
  open_time_ms bigint not null check (open_time_ms >= 0),
  open numeric not null check (open > 0),
  high numeric not null check (high > 0),
  low numeric not null check (low > 0),
  close numeric not null check (close > 0),
  volume numeric not null check (volume >= 0),
  quote_volume numeric,
  trades bigint,
  fetched_at timestamptz not null default now(),
  primary key (asset, interval, open_time_ms)
);

create or replace function public.reject_holdout_mutation()
returns trigger language plpgsql security invoker as $$
begin
  raise exception 'prospective holdout records are immutable';
end;
$$;

drop trigger if exists holdout_candles_immutable on public.toobit_shadow_holdout_candles;
create trigger holdout_candles_immutable
before update or delete on public.toobit_shadow_holdout_candles
for each row execute function public.reject_holdout_mutation();

drop trigger if exists holdout_manifest_immutable on public.toobit_shadow_holdout_manifest;
create trigger holdout_manifest_immutable
before update or delete on public.toobit_shadow_holdout_manifest
for each row execute function public.reject_holdout_mutation();

revoke all on public.toobit_shadow_holdout_manifest from public, anon, authenticated, service_role;
revoke all on public.toobit_shadow_holdout_candles from public, anon, authenticated, service_role;
grant select, insert on public.toobit_shadow_holdout_manifest to service_role;
grant select, insert on public.toobit_shadow_holdout_candles to service_role;

revoke all on function public.reject_holdout_mutation() from public, anon, authenticated, service_role;

alter table public.toobit_shadow_holdout_manifest enable row level security;
alter table public.toobit_shadow_holdout_candles enable row level security;

drop policy if exists holdout_manifest_service_role on public.toobit_shadow_holdout_manifest;
create policy holdout_manifest_service_role on public.toobit_shadow_holdout_manifest
for all to service_role using (true) with check (true);

drop policy if exists holdout_candles_service_role on public.toobit_shadow_holdout_candles;
create policy holdout_candles_service_role on public.toobit_shadow_holdout_candles
for all to service_role using (true) with check (true);
