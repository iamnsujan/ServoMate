create table if not exists public.vehicle_profiles (
    user_id uuid primary key references auth.users (id) on delete cascade,
    vehicle_make text not null,
    vehicle_model text not null,
    model_year integer not null check (model_year between 1886 and 2100),
    preferred_fuel text not null check (preferred_fuel in ('U91', 'P95', 'P98', 'DL')),
    tank_capacity_l numeric not null check (tank_capacity_l between 1 and 300),
    consumption_l_per_100km numeric not null check (consumption_l_per_100km between 0.1 and 100),
    consumption_source text not null default 'manual',
    updated_at timestamptz not null default now()
);

alter table public.vehicle_profiles enable row level security;

drop policy if exists "Users can read their own vehicle profile" on public.vehicle_profiles;
create policy "Users can read their own vehicle profile"
    on public.vehicle_profiles for select
    using (auth.uid() = user_id);

drop policy if exists "Users can create their own vehicle profile" on public.vehicle_profiles;
create policy "Users can create their own vehicle profile"
    on public.vehicle_profiles for insert
    with check (auth.uid() = user_id);

drop policy if exists "Users can update their own vehicle profile" on public.vehicle_profiles;
create policy "Users can update their own vehicle profile"
    on public.vehicle_profiles for update
    using (auth.uid() = user_id)
    with check (auth.uid() = user_id);

grant select, insert, update on public.vehicle_profiles to authenticated;

create table if not exists public.vehicle_efficiency_cache (
    make text not null,
    model text not null,
    model_year integer not null,
    consumption_l_per_100km numeric not null,
    source text not null,
    fetched_at timestamptz not null default now(),
    primary key (make, model, model_year)
);

alter table public.vehicle_efficiency_cache enable row level security;
revoke all on public.vehicle_efficiency_cache from anon, authenticated;
grant all on public.vehicle_efficiency_cache to service_role;
