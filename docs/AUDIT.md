# ServoMate repository audit

**Audit date:** 2026-12-04
**Scope:** Repository source and configuration, existing tests, local HTTP smoke checks, and the public `/account` page. The local `.env` file was not read; its contents and whether it is tracked could not be verified. Git commands were blocked by the machine's Xcode license prompt, so worktree/tracking status could not be established.

## Executive summary

ServoMate is a Python 3.10/FastAPI server-rendered web application, not a React, Next.js, or native app. It has Supabase email/password auth, vehicle profiles, a FuelCheck data client, price summaries, a weekly projection, a Folium map, location autocomplete, and route-based refuelling suggestions. The deployed `/account` page returned HTTP 200 during this audit.

The largest correctness issue is that there is no persisted fuel-price history: the weekly chart derives “actuals” from the current API response and projects the latest prices or a short observed trend. The separate spike predictor uses fixed thresholds rather than a forecast model. When live FuelCheck data is unavailable, the dashboard and prediction endpoints can substitute hard-coded sample prices without identifying them as samples. The main security concern is the fixed fallback session-signing secret; session contents also include bearer and refresh tokens in a client-held signed cookie.

No major framework change is needed to address the requested product work. Keep FastAPI and the current server-rendered application for the initial data, forecast, and UX phases; isolate and validate provider/data logic behind services. A later Capacitor wrapper can be evaluated after the web app has real, useful functionality and native-specific capabilities.

## 1. Current architecture and configuration

| Area | Observed implementation |
|---|---|
| Runtime/framework | Python 3.10; FastAPI 0.104.1, served by Uvicorn 0.24.0. |
| Routing/rendering | FastAPI routes in `app/main.py`; Jinja templates in `app/templates/`; static CSS in `app/static/css/style.css`. No client-side framework or frontend package manifest. |
| UI/data libraries | Pandas for fuel-data processing and forecasts; Folium generates an embedded map; Chart.js is loaded from jsDelivr in the dashboard template. |
| Authentication/session | Supabase Auth REST endpoints are called from `app/services/supabase_service.py`. Starlette `SessionMiddleware` stores identity and Supabase access/refresh tokens in the session cookie. |
| Database | Supabase PostgREST. `supabase/schema.sql` defines `vehicle_profiles` and `vehicle_efficiency_cache`; RLS is enabled on both, with user-scoped profile policies and service-role-only cache access. No station, price-history, or user-preference tables are defined. |
| Fuel prices | `app/services/fuel_api.py` uses `NSW_AUTH_HEADER`, the legacy `/FuelCheckApp/v1/fuel/prices` URL, and an OAuth token endpoint. The token and a single response are cached in process memory. |
| Other providers | Photon for Australian geocoding/suggestions, public OSRM for driving routes, OpenStreetMap tiles, and an optional Green Vehicle Guide SOAP service. |
| Configuration | `requirements.txt` pins Python dependencies. `.env.example` lists NSW, Supabase, session, GVG, and User-Agent settings. `.gitignore` excludes `.env`; its actual contents were deliberately not inspected. |
| Deployment/CI/native | No Vercel config, container/Procfile, CI workflow, frontend build configuration, Capacitor/Expo configuration, or native app assets were found. The supplied Vercel URL returned the account page successfully, but the deployment configuration could not be inferred from this repository. |

### Routes observed

- `GET /`, `GET /account`, `GET /profile`
- `POST /auth/signup`, `POST /auth/login`, `POST /auth/logout`
- `POST /profile`, `POST /plan`
- `GET /api/predict`, `GET /api/locations`

### Features present

| Feature | Status and implementation |
|---|---|
| Email/password sign-up and sign-in | Implemented through Supabase Auth; sign-up handles a response without a session by asking the user to confirm email. A live end-to-end account flow was not run because it would require using a real account. |
| Session refresh and sign-out | Refresh-on-request and Supabase sign-out are implemented. Session storage and secret handling need security changes described below. |
| Vehicle profile | Create/update a per-user vehicle profile, preferred fuel, tank size, and consumption; profile table has user-scoped RLS. |
| Vehicle-efficiency lookup | Optional GVG SOAP lookup and Supabase service-role cache. Requires credentials/configuration; external service terms and current response contract were not verified. |
| Fuel data | FuelCheck client with OAuth token acquisition, a 5-minute process-local response cache, and stale in-memory fallback. It can return `None`; dashboard callers then substitute sample data. |
| Fuel selector and price summaries | Dashboard selector includes U91, P95, P98, and DL; displays lowest price and, after geolocation, nearest station. The data processor also accepts E10 but the UI does not offer it. |
| Weekly chart and spike indicator | Implemented in `app/services/analytics.py`; see correctness findings below. |
| Map | Folium/OpenStreetMap map with up to 10 cheapest stations and, with location, up to 10 nearest stations. It is an embedded generated map, not a clustered interactive application map. |
| Location lookup | Debounced Photon suggestions for route origin/destination; `/api/locations` requires an authenticated session and rejects queries longer than 200 characters. |
| Route fuel-stop planning | Geocodes origin/destination, calls OSRM, applies vehicle consumption and a 15% reserve, then ranks reachable matching stations by price. |
| Responsive styling and basic accessibility | Responsive CSS and semantic headings, form labels, an accessible text table for chart data, and an `aria-label` on the chart are present. Significant keyboard/contrast/touch-target gaps remain. |
| Favorites, alerts, station detail/history, search, settings, guest access, onboarding, push, native features | Not implemented in the inspected repository. |

## 2. Broken, misleading, or unverified behavior

### Reproduced during this audit

- `GET /` without a session returned **303** to `/account`; `GET /account` returned **200**.
- `GET /api/locations?q=Sydney` without a session returned **401**. `GET /api/predict` without a session returned **200**, so that endpoint is public.
- The deployed `https://servo-mate.vercel.app/account` page returned **200** and rendered the sign-in page.
- `venv/bin/python -m unittest discover -s tests -v` passed all **9 existing tests**. These tests cover weekly projection behavior, map selection, route calculations, Photon filtering, GVG parsing, and one Supabase-key fallback. They do not test FuelCheck responses/authentication, FastAPI routes, full auth flows, or the database schema.
- The first local server start failed because the existing virtual environment lacked `itsdangerous`, which is already declared in `requirements.txt`. Installing that declared dependency allowed the app to start. FastAPI's `TestClient` could not be used because `httpx` is not installed or declared; direct HTTP checks were used instead.

### Confirmed by source

- **Forecast is not a historical forecast:** there are no price-history tables or ingestion jobs. `build_weekly_forecast` derives daily values from the current response's `lastupdated` values and linearly extrapolates from the first/last dates it sees. A single current snapshot is not a reliable seven-day prediction; dates with no observations are not backed by stored history.
- **Spike predictor is a fixed heuristic:** `predict_fuel_spike` examines U91's current mean and maps hard-coded thresholds (`<185`, `>195`, otherwise) to fixed percentages and recommendations. It does not detect a cycle, estimate calibrated probabilities, backtest, or use historical price data.
- **Sample prices can look live:** `get_dummy_data()` contains example stations/prices dated 2023. Dashboard, trip planning, and `/api/predict` fall back to those records when the live fetch returns no data. The response/UI does not mark them as sample data or show their age.
- **Degraded state is incomplete:** an expired cached response can be returned from memory without a stale indicator, but cache is per process and is lost on restart. There is no persisted last-known snapshot or “updated X min ago” label.
- **FuelCheck integration is not the requested contract:** the client targets the legacy `FuelCheckApp/v1/fuel/prices` endpoint and authenticates using `NSW_AUTH_HEADER`. It does not implement the requested FuelPriceCheck v2 nearby/location/station endpoints or FuelCheckRefData lookup. No live FuelCheck response schema validation is present. Exact provider contracts and credentials were not tested in this audit.
- **Smallest tested UI coverage is insufficient for product claims:** the 9 tests pass, but there are no route/auth integration or browser tests. External API behavior is mocked only for Photon/OSRM-related tests.
- **Runtime dependency mismatch in the local environment:** `itsdangerous` was missing from the pre-existing virtual environment despite being pinned in `requirements.txt`; the manifest itself includes it. `httpx`, needed by Starlette's `TestClient`, is absent and is not declared as a test dependency.

### Not verified

- Live sign-up, confirmation, login, refresh, Supabase RLS enforcement, profile writes, NSW FuelCheck calls, GVG credentials/data, and production error rates were not exercised.
- No claim is made that the deployed version is byte-for-byte identical to this checkout.
- Lighthouse, load tests, screen-reader tests, and current API-provider terms/approval were not measured or checked.

## 3. Security findings

1. **High priority — hard-coded session signing fallback.** `app/main.py` supplies `local-development-only-secret-change-before-deploy` when `SESSION_SECRET` is absent. If deployed without the variable, session cookies can be forged. Fail closed in production and require a cryptographically random secret.
2. **High priority — Supabase bearer tokens are in the client-held session.** The app stores access and refresh tokens in Starlette's signed cookie session. Signing prevents undetected modification but does not encrypt cookie contents. The cookie is HttpOnly by Starlette default, but users and any party obtaining the cookie can read its payload. Prefer an opaque server-side session identifier and store tokens server-side; rotate/invalidate sessions on auth transitions.
3. **Secure-cookie configuration is opt-in.** `COOKIE_SECURE` defaults to false in code and `.env.example`; HTTPS deployments must explicitly set it true. Verify production configuration and add secure headers.
4. **No explicit CSRF token checks.** Mutating routes are form POSTs with session middleware configured as `SameSite=Lax`, which mitigates common cross-site POSTs but is not a substitute for an explicit CSRF defense and origin checks.
5. **No application rate limiting.** In particular, `/api/predict` is unauthenticated and can trigger upstream work; location search and authentication endpoints also have no app-level request throttling.
6. **Validation is partial.** FuelCheck and GVG payloads are not validated against schemas. Location query length is bounded, but latitude/longitude lack explicit geographic bounds; route/profile text fields lack explicit maximum lengths. Supabase/server provider validation is not a replacement for request validation.
7. **Security headers are not configured in the inspected app.** No CSP, HSTS, `X-Content-Type-Options`, or `Referrer-Policy` middleware/configuration was found. Chart.js and Google Fonts are third-party runtime resources; the Chart.js URL is version-pinned but has no SRI integrity attribute.
8. **Secret exposure review is incomplete by design.** `.env.example` contains placeholders and templates do not reference provider keys. The actual `.env` was not opened or emitted. `.gitignore` excludes `.env`, but Git's tracking status could not be checked because Git commands were blocked by the machine's Xcode license prompt.
9. **Positive control:** Supabase vehicle profiles have RLS policies tied to `auth.uid()`, and the efficiency cache is restricted to the service role in the supplied SQL schema.

## 4. Performance findings

- FastAPI request handlers are declared `async` but call synchronous `requests`, Pandas, and Folium code directly. Provider latency and map/forecast computation can block the event loop.
- A dashboard request may fetch and process the full price response and regenerate a Folium document. The in-memory five-minute cache is process-local, so multiple workers can repeat upstream calls and do not share cached state.
- Token refresh and data fetch lack in-flight deduplication and retry/backoff. A failed fetch has no durable stale-data source.
- Distance calculation uses row-wise `DataFrame.apply`; no evidence shows this is currently the dominant bottleneck, but it will scale poorly as station/price records grow.
- The map is regenerated server-side and embeds a separate Folium map document; it has no marker clustering. There is no pagination or geographic database index because station data is not persisted.
- UI depends on external font, chart, map tile, geocoding, and routing services. No offline shell/service worker or performance budget is configured.
- No Lighthouse, LCP, concurrency, or production performance measurements were available, so performance targets remain unverified.

## 5. Accessibility and responsive-design findings

- Positive: HTML declares English and a viewport; profile and auth inputs have labels; headings and the forecast data table are semantic; the chart has an accessible label; location failures are surfaced to users.
- `button { outline: none; }` globally removes browser focus outlines. Only autocomplete buttons define a focus-visible replacement; other buttons and form controls lack a consistent visible focus style.
- Button/control padding is generally below the requested 44px minimum touch target. No `prefers-reduced-motion` treatment was found for animated transitions.
- Autocomplete uses a list role and expanded state but lacks listbox/option semantics and arrow-key selection. Geolocation failure uses `alert()` and logs details to the console rather than an inline accessible status.
- Price marker colors and risk meter colors need accompanying non-color labels/indicators and contrast verification. No documented WCAG 2.2 AA or screen-reader audit exists.
- Mobile layout collapses several grids at 768px, but there are no visual tests across the requested device widths or explicit safe-area handling.

## 6. Technical debt and missing delivery controls

- Provider configuration, cache state, request code, pandas processing, templates, and route orchestration are tightly coupled in a small set of modules. `app/main.py` owns authentication, sessions, profile validation, routing, and dashboard preparation.
- The repository has unit tests but no dedicated integration/E2E test setup, CI workflow, lint/type-check/format configuration, dependency audit, structured logging, or error monitoring.
- Diagnostics use `print()` in FuelCheck error paths; one OAuth path catches broad exceptions and falls back to `None`, obscuring failure classification.
- The app includes hard-coded demo data and placeholder predictor logic in production code paths.
- `README.md` describes an API/prediction engine but explicitly calls the spike logic placeholder. It does not describe the required user-facing disclaimer for sample/degraded data.
- No product privacy policy, terms, support page, account deletion, data-attribution UI, native app configuration, or store-release documentation is present.

## 7. Recommended target architecture (no framework change)

1. **Keep FastAPI/Jinja initially.** Avoid a framework migration; it is not required for the requested functionality and would add risk before the data contract is reliable.
2. **Provider boundary:** create a server-only FuelCheck client with explicit config validation, token lifecycle, async-safe/concurrency-aware caching, bounded retries/backoff, request/response validation, and normalized station/price types. Never pass NSW credentials to templates or browser code.
3. **Persistence:** extend Supabase with stations, timestamped price snapshots, user preferences, and the required indexes/RLS. Add a scheduled server-side ingestion job with observable failures and preserve last-known data for an honest degraded state.
4. **Forecast module:** implement pure, tested daily aggregation and forecasting functions over persisted regional history. Compare the seasonal-naive baseline with candidates using rolling backtests; return estimate bounds, data sufficiency, and recommendation metadata.
5. **API/service composition:** keep route handlers thin; put validation and business logic in services. Use async-compatible provider/database calls or safely isolate blocking operations. Add route-level auth/CSRF/rate-limit policy explicitly.
6. **UI evolution:** build reusable, accessible server-rendered components and CSS tokens first; add map, chart, and navigation enhancements without a client framework unless later requirements justify one. Make stale/limited-data states prominent and never render sample records as live data.
7. **Quality/security:** add focused API integration tests with mocked provider contracts, forecast unit/backtest fixtures, browser tests for auth/search/alerts, strict validation, secure server-side sessions, headers, structured logs, CI, and dependency auditing.
8. **Mobile packaging:** after web workflows are complete, assess Capacitor for native geolocation, push, haptics, sharing, and deep links. Do not treat a web wrapper alone as an app-store-ready deliverable.

## Audit verification commands

From the repository root:

```bash
venv/bin/python -m unittest discover -s tests -v
venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8765
curl -i http://127.0.0.1:8765/
curl -i http://127.0.0.1:8765/account
curl -i 'http://127.0.0.1:8765/api/locations?q=Sydney'
curl -i 'http://127.0.0.1:8765/api/forecast?fueltype=U91&region=sydney_metro'
```

The test command passed all 9 tests. HTTP checks returned the statuses recorded above after restoring the already-declared `itsdangerous` package to the local virtual environment. Stop the local server with Ctrl-C after the checks.

## Phase 1 follow-up (2026-12-04)

- Added a server-side FuelPriceCheck v2 client with OAuth token caching, response caching, in-flight request coalescing, retries with exponential backoff, Pydantic response validation, NSW-only normalization, and labelled stale-cache behavior.
- Live responses verified the full snapshot, nearby, station, and reference-data response shapes. The full snapshot included NSW and TAS records and non-positive prices; the client now filters to NSW, excludes non-positive prices with a warning, and associates station-endpoint prices with the requested station code.
- The v2 nearby endpoint returned live prices. The v2 location endpoint returned HTTP 200 but zero stations/prices for Sydney and postcode 2000, with and without a reference point. The server route now geocodes such a query and uses the verified nearby endpoint as a clearly labelled fallback; an unmatched location returns an explicit 422 instead of silent empty results.
- Removed the production fallback to hard-coded 2023 sample fuel data. When neither live nor cached prices are available, the dashboard/API now presents an unavailable state instead of fabricated prices.
- Added Supabase tables/indexes/RLS for stations, price snapshots, and user preferences, plus service-role persistence and an authenticated Vercel Cron endpoint. The original two-hour schedule was rejected by Vercel Hobby and has been changed to daily. Live persistence and cron execution remain unverified: the user confirmed `SUPABASE_SERVICE_ROLE_KEY` and `CRON_SECRET` exist in Vercel, but they are absent from this local environment and Vercel settings are not accessible here.
- The NSW API portal documents a free monthly call quota and a Premium custom licensing agreement, but the reviewed material does not explicitly authorize app-store/commercial redistribution. Written approval remains outstanding. The two-hour Vercel schedule also requires a Vercel plan that supports more than daily cron runs.

## Phase 2 follow-up (2026-12-04)

- Added the pure forecast engine in `app/services/forecast.py`, including data-derived cycle detection, rolling backtests, baseline-versus-trend model selection, 80% empirical bands, recommendation metadata, and explicit no-data/limited-data states.
- Added the regional daily-average Supabase RPC and `/api/forecast` route. Forecast history uses app snapshot time for `observed_at` and preserves FuelCheck's timestamp separately, so unchanged prices from scheduled pulls still form a historical series.
- Removed the previous fixed-threshold spike indicator and projections made from a single live response. The dashboard now explains that no forecast is displayed until sufficient regional history exists.
- Regional labels currently use documented approximate CBD-distance areas, not official administrative boundaries. The RPC, API behavior, edge cases, and model fixtures are tested locally; no live regional history is available until the schema is applied and scheduled ingestion succeeds.
- Phase 1/2 verification: all 36 unit tests passed; `compileall` and Jinja dashboard-template parsing passed. No repository lint, type-check, or frontend build command is configured.
