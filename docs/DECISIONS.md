# ServoMate implementation decisions

## Phase 0 — Architecture

- Retain FastAPI, Jinja templates, and the Python service layer. The current repository does not require a framework migration to deliver the data, forecast, and UX work.
- Build and validate the server-side data contract before adding a new frontend framework or native wrapper.

## Phase 1 — Fuel data

- Use the `FuelPriceCheck/v2` and `FuelCheckRefData/v2` path prefixes beneath `NSW_API_BASE_URL`; the existing `FuelCheckApp/v1` endpoint is not used for new reads.
- The live nearby endpoint returned `HTTP 400` when `radius` was JSON numeric and identified `$.radius` as requiring a string. Sending the radius as a string then returned `HTTP 200`. Keep that provider wire-format detail isolated in the server client.
- The nearby endpoint accepted latitude and longitude as strings, and the live v2 response returned `stations` and `prices` arrays. The full snapshot returned the same top-level arrays. The station-specific endpoint returns a `prices` array whose records omit `stationcode`; associate those prices with the requested station code.
- Reference-data responses expose `stations`, `brands`, `fueltypes`, `sortfields`, and `trendperiods` as `{ "items": [...] }`. Fuel type records use `code` and `name`; sort field codes observed are `Price` and `Distance`.
- Live nearby responses contain `stations` and `prices` arrays. Station records expose `code`, `name`, `brand`, `address`, `location`, `state`, `stationid`, and `brandid`; price records expose `stationcode`, `fueltype`, `price`, `lastupdated`, `priceunit`, and `state`.
- The v2 full snapshot includes both NSW and TAS. Keep NSW stations only. The real snapshot also included 900 non-positive price records; validate their numeric shape, log their count, and omit them rather than allowing them into ranking or database writes.
- Use the station `code` as the normalized station ID because the price records and station-specific endpoint refer to `stationcode`/station code. The provider does not include separate `suburb` or `postcode` fields in the observed station shape; leave those optional rather than deriving them unreliably from address text.
- Cache nearby results for five minutes, full snapshots for ten minutes, and reference data for six hours. On a provider error, reuse an in-process snapshot for at most seven days and visibly label its last successful fetch time. Do not substitute fabricated station data.
- The production Vercel Cron schedule is daily at 00:00 UTC (`0 0 * * *`) because the Hobby deployment rejected the requested two-hour schedule. Restore `0 */2 * * *` after upgrading to a plan that supports more frequent runs.
- The API portal lists 2,500 monthly calls for the free tier and a custom service licensing agreement for Premium. The retrieved terms do not explicitly confirm commercial/app-store redistribution. Obtain written approval from the NSW API team before launch; attribution alone is not treated as sufficient approval.
- The location endpoint returned HTTP 200 with zero stations/prices for Sydney and postcode 2000, both with and without a reference point. The server route therefore geocodes an empty location result and retries through the verified nearby endpoint, explicitly labelling that fallback and its radius. If the location cannot be matched or the nearby request fails, it returns an error rather than silent empty data.

## Phase 2 — Forecast

- `price_snapshots.observed_at` records when this app fetched a price, while `provider_updated_at` retains FuelCheck's own update timestamp. Reusing the provider timestamp as the snapshot key would deduplicate unchanged prices across scheduled pulls and prevent daily history from forming.
- The regional history RPC groups prices by Sydney-local calendar day, first averaging snapshots per station/day and then averaging stations within the region. Approximate market groups use distance from the CBD: Sydney within 65 km, Newcastle/Hunter within 60 km, Wollongong/Illawarra within 45 km; stations outside those areas are Regional NSW. Overlap is resolved in Newcastle, Wollongong, then Sydney order. These are product groupings, not official administrative boundaries.
- `/api/forecast` (also aliased at `/api/predict`) requires a fuel type and region. It returns no forecast for an empty history, labels histories under 14 daily observations as limited, and labels all outputs as estimates.
- The pure model detects a cycle using detrended autocorrelation over candidate lags, compares seasonal-naive against seasonal-naive plus a robust exponentially weighted trend using rolling 7-day backtests, and reports MAE/MAPE. The selected model's empirical 80th-percentile absolute backtest error forms the forecast band; limited histories use observed daily changes and retain the limited-data label.
- Removed the old fixed-price spike thresholds and current-snapshot linear projections from the dashboard. The dashboard now tells users why a regional forecast is not shown rather than presenting a heuristic as a real forecast.
- Live regional history remains unavailable until `supabase/schema.sql` is applied and scheduled snapshot ingestion has run. The database RPC and history parsing are covered with mocked tests only.

## Deployment scheduling

- Vercel rejected the two-hour cron during production deployment because the project is on Hobby. Use a daily schedule to keep the application deployable; the requested 1–3 hour ingestion cadence still requires a Vercel plan upgrade.

## Blocking configuration

- The user confirmed `SUPABASE_SERVICE_ROLE_KEY` and `CRON_SECRET` are configured in Vercel only; local checks still report both as missing. Live Vercel settings are not accessible from this workspace, so database writes and authenticated cron execution are covered by mocked tests but not verified against the deployed environment. Do not paste either secret into chat.

## References

- [NSW API.NSW Fuel API product and usage terms](https://api.nsw.gov.au/Product/Index/22)
- [TfNSW Open Data FuelCheck resource and license metadata](https://opendata.transport.nsw.gov.au/data/dataset/fuelcheck/resource/26ae4ad0-c397-4c54-92a2-983a47d0d4ac)
- [Vercel Cron usage and pricing](https://vercel.com/docs/schedules/cron-jobs/usage-and-pricing)
