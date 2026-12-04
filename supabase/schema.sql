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

create extension if not exists postgis with schema extensions;

create table if not exists public.stations (
    id text primary key,
    name text not null,
    brand text,
    address text,
    suburb text,
    postcode text,
    lat double precision not null check (lat between -90 and 90),
    lng double precision not null check (lng between -180 and 180),
    location extensions.geography(point, 4326),
    updated_at timestamptz not null default now()
);

create or replace function public.set_station_location()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
    new.location := extensions.st_setsrid(
        extensions.st_makepoint(new.lng, new.lat),
        4326
    )::extensions.geography;
    new.updated_at := now();
    return new;
end;
$$;

drop trigger if exists set_station_location on public.stations;
create trigger set_station_location
    before insert or update on public.stations
    for each row execute function public.set_station_location();

create index if not exists stations_location_idx
    on public.stations using gist (location);
create index if not exists stations_suburb_postcode_idx
    on public.stations (suburb, postcode);

create table if not exists public.price_snapshots (
    station_id text not null references public.stations (id) on delete cascade,
    fuel_type text not null check (fuel_type in ('U91', 'E10', 'P95', 'P98', 'DL', 'PDL', 'LPG', 'E85')),
    price numeric(7, 2) not null check (price > 0),
    observed_at timestamptz not null,
    provider_updated_at timestamptz not null,
    primary key (station_id, fuel_type, observed_at)
);

alter table public.price_snapshots
    add column if not exists provider_updated_at timestamptz;
update public.price_snapshots
    set provider_updated_at = observed_at
    where provider_updated_at is null;
alter table public.price_snapshots
    alter column provider_updated_at set not null;

create index if not exists price_snapshots_fuel_observed_idx
    on public.price_snapshots (fuel_type, observed_at desc);
create index if not exists price_snapshots_station_fuel_observed_idx
    on public.price_snapshots (station_id, fuel_type, observed_at desc);

create or replace function public.get_daily_fuel_averages(
    p_fuel_type text,
    p_region text,
    p_days integer default 90
)
returns table (observed_day date, average_cents numeric, station_count bigint)
language sql
stable
security invoker
set search_path = ''
as $$
    with station_regions as (
        select
            station.id,
            case
                when extensions.st_distance(
                    station.location,
                    extensions.st_setsrid(
                        extensions.st_makepoint(151.7817, -32.9283),
                        4326
                    )::extensions.geography
                ) <= 60000 then 'newcastle_hunter'
                when extensions.st_distance(
                    station.location,
                    extensions.st_setsrid(
                        extensions.st_makepoint(150.8931, -34.4278),
                        4326
                    )::extensions.geography
                ) <= 45000 then 'wollongong_illawarra'
                when extensions.st_distance(
                    station.location,
                    extensions.st_setsrid(
                        extensions.st_makepoint(151.2093, -33.8688),
                        4326
                    )::extensions.geography
                ) <= 65000 then 'sydney_metro'
                else 'regional_nsw'
            end as region
        from public.stations as station
        where station.location is not null
    ),
    daily_station_prices as (
        select
            snapshot.station_id,
            (snapshot.observed_at at time zone 'Australia/Sydney')::date as observed_day,
            avg(snapshot.price) as average_station_price
        from public.price_snapshots as snapshot
        where snapshot.fuel_type = p_fuel_type
          and snapshot.observed_at >= now() - make_interval(
              days => least(greatest(coalesce(p_days, 90), 1), 365)
          )
        group by
            snapshot.station_id,
            (snapshot.observed_at at time zone 'Australia/Sydney')::date
    )
    select
        daily.observed_day,
        round(avg(daily.average_station_price), 2) as average_cents,
        count(*) as station_count
    from daily_station_prices as daily
    join station_regions as region on region.id = daily.station_id
    where region.region = p_region
      and p_fuel_type in ('U91', 'E10', 'P95', 'P98', 'DL', 'PDL', 'LPG', 'E85')
      and p_region in (
          'sydney_metro',
          'newcastle_hunter',
          'wollongong_illawarra',
          'regional_nsw'
      )
    group by daily.observed_day
    order by daily.observed_day;
$$;

create table if not exists public.user_prefs (
    user_id uuid primary key references auth.users (id) on delete cascade,
    default_fuel text not null default 'U91'
        check (default_fuel in ('U91', 'E10', 'P95', 'P98', 'DL', 'PDL', 'LPG', 'E85')),
    search_radius_km integer not null default 10 check (search_radius_km between 1 and 100),
    tank_capacity_l numeric(6, 2) check (tank_capacity_l between 1 and 300),
    consumption_l_per_100km numeric(6, 2)
        check (consumption_l_per_100km between 0.1 and 100),
    notifications_enabled boolean not null default false,
    theme text not null default 'system' check (theme in ('light', 'dark', 'system')),
    updated_at timestamptz not null default now()
);

alter table public.stations enable row level security;
alter table public.price_snapshots enable row level security;
alter table public.user_prefs enable row level security;

drop policy if exists "Fuel data is readable by everyone" on public.stations;
create policy "Fuel data is readable by everyone"
    on public.stations for select using (true);
drop policy if exists "Price snapshots are readable by everyone" on public.price_snapshots;
create policy "Price snapshots are readable by everyone"
    on public.price_snapshots for select using (true);

drop policy if exists "Users can read their own preferences" on public.user_prefs;
create policy "Users can read their own preferences"
    on public.user_prefs for select using (auth.uid() = user_id);
drop policy if exists "Users can create their own preferences" on public.user_prefs;
create policy "Users can create their own preferences"
    on public.user_prefs for insert with check (auth.uid() = user_id);
drop policy if exists "Users can update their own preferences" on public.user_prefs;
create policy "Users can update their own preferences"
    on public.user_prefs for update
    using (auth.uid() = user_id)
    with check (auth.uid() = user_id);
drop policy if exists "Users can delete their own preferences" on public.user_prefs;
create policy "Users can delete their own preferences"
    on public.user_prefs for delete using (auth.uid() = user_id);

grant select on public.stations, public.price_snapshots to anon, authenticated;
grant execute on function public.get_daily_fuel_averages(text, text, integer)
    to anon, authenticated, service_role;
grant select, insert, update, delete on public.user_prefs to authenticated;
grant all on public.stations, public.price_snapshots, public.user_prefs to service_role;
