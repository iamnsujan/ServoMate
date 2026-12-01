# ServoMate ⛽

Predictive Fuel Cycle Tracker & Dashboard for New South Wales.

## Features
- **FastAPI Backend**: API for fetching and processing NSW fuel data.
- **Supabase Accounts**: Email/password sign-up with email confirmation and per-user vehicle profiles.
- **Vehicle-aware Planning**: Fuel preference, vehicle tank capacity, and fuel-consumption estimates inform route refuelling suggestions.
- **Route Planning**: OpenStreetMap-based driving routes with fuel stations screened against the vehicle's estimated range.
- **Data Analytics Pipeline**: Pandas-powered processing to clean API responses, show daily actual and estimated fuel prices for the current week, and predict price spikes.
- **Interactive Mapping**: Folium-generated OpenStreetMap map showing the top 10 cheapest stations and, when a location is set, the top 10 nearest stations.
- **Premium UI**: Modern, glassmorphism-styled dashboard using HTML/CSS (Vanilla).

## Setup Instructions

1. **Clone the repository / Enter the directory**
   ```bash
   cd ServoMate
   ```

2. **Create a virtual environment (Optional but recommended)**
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   ```

3. **Install Dependencies**
   ```bash
   pip install -r requirements.txt
   ```

4. **Configure Supabase**
   Create a `.env` file in the root directory based on `.env.example`:
   ```bash
   cp .env.example .env
   ```
   In `.env`, set `SUPABASE_URL`, either `SUPABASE_ANON_KEY` or `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, and a unique random `SESSION_SECRET`. Set `COOKIE_SECURE=true` when serving the app over HTTPS. Keep the service-role key and all provider credentials server-side; never put them in HTML or browser JavaScript. The Vercel Supabase integration provides `SUPABASE_PUBLISHABLE_KEY`, which the app accepts as a fallback.

   In the Supabase dashboard, enable email confirmations and configure the project Site URL and allowed redirect URLs for the host serving ServoMate. Then run [`supabase/schema.sql`](./supabase/schema.sql) in the Supabase SQL Editor. The profile table is protected by row-level security; the server-only service key is used for shared vehicle reference caching.

5. **Configure data providers**
   - To fetch model fuel-consumption references from the Australian Green Vehicle Guide, set `GVG_LOGIN` and `GVG_PASSWORD` if you have authorized web-service credentials. Lookup results are cached in Supabase. If lookup is unavailable, enter the vehicle's observed L/100 km manually. GVG values are ADR test-cycle references, not a promise of real-world consumption; confirm the service's data-use terms before caching or redistributing its data.
   - Starting-point and destination suggestions and geocoding use Photon with an Australia filter; routes use OSRM, all using OpenStreetMap data. The map also uses OpenStreetMap tiles. Public endpoints have usage policies, community-maintained coverage, and no production SLA; configure hosted providers before deploying for significant traffic. Set `APP_USER_AGENT` to a descriptive app identifier with contact details.
   - Configure `NSW_AUTH_HEADER` with your NSW FuelCheck Basic Auth value to use live fuel prices. Without it, the dashboard uses sample data.

Weekly actual prices are daily averages of timestamped station prices. Estimates from today onward carry forward the latest available average and use this week's observed trend when available. They are indicative estimates, not an ML forecast or a record of historical prices.

6. **Run the Application**
   ```bash
   uvicorn app.main:app --reload
   ```

7. **View the Dashboard**
   Open your browser and navigate to: `http://127.0.0.1:8000`

Create an account and confirm the email, sign in, and add your vehicle profile. The preferred fuel type is used by default. For route planning, enter origin, destination, and the current fuel remaining in litres; the planner estimates range using the profile's consumption and keeps a 15% reserve.

## Expanding the Prediction Engine
The predictive logic is located in `app/services/analytics.py` -> `predict_fuel_spike(df)`. It currently uses a placeholder threshold logic. You can expand this by integrating an ML model or more complex time-series analysis logic!
