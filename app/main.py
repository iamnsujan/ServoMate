import logging
import os
import secrets
import time
from typing import Literal, Optional
from urllib.parse import parse_qs, urlencode

import pandas as pd
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

load_dotenv()

from app.services.analytics import calculate_distances, process_fuel_data
from app.services.fuel_api import (
    FUEL_TYPE_NAMES,
    FuelAPIError,
    FuelDataSnapshot,
    fetch_fuel_data,
    fetch_nearby_prices,
    fetch_prices_for_location,
    fetch_reference_data,
    fetch_station_prices,
)
from app.services.forecast import forecast_prices
from app.services.map_generator import generate_cheapest_stations_map
from app.services.route_planner import (
    RoutePlanningError,
    geocode_location,
    plan_refuel,
    search_locations,
)
from app.services.supabase_service import (
    SupabaseError,
    get_daily_price_averages,
    get_vehicle_profile,
    refresh_session,
    save_fuel_snapshot,
    save_vehicle_profile,
    sign_in,
    sign_out,
    sign_up,
)
from app.services.vehicle_data import VehicleDataError, lookup_efficiency

app = FastAPI(title="ServoMate API", version="1.0.0")
app.add_middleware(
    SessionMiddleware,
    secret_key=os.getenv("SESSION_SECRET", "local-development-only-secret-change-before-deploy"),
    max_age=60 * 60 * 24 * 7,
    same_site="lax",
    https_only=os.getenv("COOKIE_SECURE", "false").lower() == "true",
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
templates = Jinja2Templates(directory=os.path.join(BASE_DIR, "templates"))
app.mount("/static", StaticFiles(directory=os.path.join(BASE_DIR, "static")), name="static")
logger = logging.getLogger(__name__)

FUEL_OPTIONS = FUEL_TYPE_NAMES


def _redirect(path: str, message: str | None = None, error: str | None = None) -> RedirectResponse:
    query = {}
    if message:
        query["notice"] = message
    if error:
        query["error"] = error
    return RedirectResponse(f"{path}?{urlencode(query)}" if query else path, status_code=303)


async def _form_data(request: Request) -> dict[str, str]:
    body = (await request.body()).decode("utf-8")
    return {key: values[-1] for key, values in parse_qs(body, keep_blank_values=True).items()}


def _identity(request: Request) -> dict | None:
    identity = request.session.get("identity")
    if not identity or not request.session.get("access_token"):
        return None

    if request.session.get("expires_at", 0) <= time.time() + 60:
        refresh_token = request.session.get("refresh_token")
        if not refresh_token:
            request.session.clear()
            return None
        refreshed = refresh_session(refresh_token)
        request.session["access_token"] = refreshed["access_token"]
        request.session["refresh_token"] = refreshed.get("refresh_token", refresh_token)
        request.session["expires_at"] = time.time() + int(refreshed.get("expires_in", 3600))
        refreshed_user = refreshed.get("user", identity)
        identity = {"id": refreshed_user["id"], "email": refreshed_user.get("email", "")}
        request.session["identity"] = identity
    return identity


def _save_login(request: Request, auth_data: dict) -> None:
    identity = auth_data.get("user") or {}
    if not auth_data.get("access_token") or not identity.get("id"):
        raise SupabaseError("Supabase did not return a signed-in session.")
    request.session.clear()
    request.session["identity"] = {"id": identity["id"], "email": identity.get("email", "")}
    request.session["access_token"] = auth_data["access_token"]
    request.session["refresh_token"] = auth_data.get("refresh_token")
    request.session["expires_at"] = time.time() + int(auth_data.get("expires_in", 3600))


def _render_profile(
    request: Request,
    profile: dict | None,
    identity: dict,
    notice: str | None = None,
    error: str | None = None,
    values: dict | None = None,
) -> HTMLResponse:
    context = {
        "request": request,
        "profile": profile or {},
        "values": values or profile or {},
        "identity": identity,
        "fuel_options": FUEL_OPTIONS,
        "notice": notice,
        "error": error,
    }
    return templates.TemplateResponse("profile.html", context)


def _dashboard_context(
    request: Request,
    identity: dict,
    profile: dict,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    fuel: str | None = None,
    route_plan: dict | None = None,
    route_error: str | None = None,
    fuel_snapshot: FuelDataSnapshot | None = None,
    fetch_fuel: bool = True,
) -> HTMLResponse:
    data_error = None
    if fetch_fuel:
        try:
            fuel_snapshot = fetch_fuel_data()
        except FuelAPIError as error:
            logger.warning("FuelCheck data unavailable for dashboard: %s", error)
            data_error = "Fuel price data is temporarily unavailable; no sample prices are shown."
    raw_data = fuel_snapshot.to_fuelcheck_payload() if fuel_snapshot else {}
    df = process_fuel_data(raw_data)

    if lat is not None and lng is not None:
        df = calculate_distances(df, lat, lng)

    selected_fuel = fuel if fuel in FUEL_OPTIONS else profile.get("preferred_fuel", "U91")
    selected_fuel = selected_fuel if selected_fuel in FUEL_OPTIONS else "U91"
    fuel_df = df[df["fueltype"] == selected_fuel] if not df.empty and "fueltype" in df.columns else pd.DataFrame()
    cheapest = None
    closest = None

    if not fuel_df.empty and "price" in fuel_df.columns:
        sort_cols = ["price", "distance_km"] if "distance_km" in fuel_df.columns else ["price"]
        row = fuel_df.sort_values(by=sort_cols, ascending=True).iloc[0]
        distance = row.get("distance_km")
        cheapest = {
            "name": row.get("stationname"),
            "price": row.get("price"),
            "dist": round(float(distance), 1) if pd.notna(distance) else None,
        }

    if not fuel_df.empty and "distance_km" in fuel_df.columns:
        row = fuel_df.sort_values(by=["distance_km", "price"], ascending=True).iloc[0]
        distance = row.get("distance_km")
        closest = {
            "name": row.get("stationname"),
            "price": row.get("price"),
            "dist": round(float(distance), 1) if pd.notna(distance) else None,
        }

    map_html = generate_cheapest_stations_map(
        df, top_n=10, fuel_type=selected_fuel, user_lat=lat, user_lng=lng
    )
    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "identity": identity,
            "profile": profile,
            "fuel_options": FUEL_OPTIONS,
            "map_html": map_html,
            "has_location": lat is not None and lng is not None,
            "current_fuel": selected_fuel,
            "cheapest": cheapest,
            "closest": closest,
            "user_lat": lat,
            "user_lng": lng,
            "route_plan": route_plan,
            "route_error": route_error,
            "data_available": fuel_snapshot is not None,
            "data_notice": (
                f"Showing cached prices last updated {fuel_snapshot.age_minutes} min ago; live FuelCheck data is temporarily unavailable."
                if fuel_snapshot and fuel_snapshot.stale
                else f"Prices updated {fuel_snapshot.age_minutes} min ago."
                if fuel_snapshot
                else data_error or "Fuel price data is currently unavailable; no sample prices are shown."
            ),
        },
    )


@app.get("/account", response_class=HTMLResponse)
async def account(request: Request):
    try:
        identity = _identity(request)
    except SupabaseError as error:
        request.session.clear()
        return _redirect("/account", error=str(error))
    if identity:
        return _redirect("/")
    return templates.TemplateResponse(
        "account.html",
        {
            "request": request,
            "notice": request.query_params.get("notice"),
            "error": request.query_params.get("error"),
        },
    )


@app.post("/auth/signup")
async def create_account(request: Request):
    form = await _form_data(request)
    email = form.get("email", "").strip()
    password = form.get("password", "")
    if not email or len(password) < 8:
        return _redirect("/account", error="Enter an email and a password of at least 8 characters.")
    try:
        result = sign_up(email, password)
        if result.get("access_token") and result.get("user", {}).get("id"):
            _save_login(request, result)
            return _redirect("/profile", message="Account created. Add your vehicle details.")
    except SupabaseError as error:
        return _redirect("/account", error=str(error))
    return _redirect("/account", message="Check your email to confirm your account, then sign in.")


@app.post("/auth/login")
async def login(request: Request):
    form = await _form_data(request)
    try:
        result = sign_in(form.get("email", "").strip(), form.get("password", ""))
        _save_login(request, result)
        return _redirect("/")
    except SupabaseError as error:
        return _redirect("/account", error=str(error))


@app.post("/auth/logout")
async def logout(request: Request):
    access_token = request.session.get("access_token")
    try:
        if access_token:
            sign_out(access_token)
    except SupabaseError as error:
        request.session.clear()
        return _redirect("/account", error=f"Signed out locally; Supabase sign-out failed: {error}")
    request.session.clear()
    return _redirect("/account", message="You have been signed out.")


@app.get("/profile", response_class=HTMLResponse)
async def profile_page(request: Request):
    try:
        identity = _identity(request)
        if not identity:
            return _redirect("/account", error="Sign in to add a vehicle.")
        profile = get_vehicle_profile(identity["id"], request.session["access_token"])
        return _render_profile(request, profile, identity)
    except SupabaseError as error:
        return _redirect("/account", error=str(error))


@app.post("/profile")
async def update_profile(request: Request):
    try:
        identity = _identity(request)
    except SupabaseError as error:
        request.session.clear()
        return _redirect("/account", error=str(error))
    if not identity:
        return _redirect("/account", error="Sign in to add a vehicle.")
    form = await _form_data(request)
    values = {
        "vehicle_make": form.get("vehicle_make", "").strip(),
        "vehicle_model": form.get("vehicle_model", "").strip(),
        "model_year": form.get("model_year", "").strip(),
        "preferred_fuel": form.get("preferred_fuel", ""),
        "tank_capacity_l": form.get("tank_capacity_l", "").strip(),
        "consumption_l_per_100km": form.get("consumption_l_per_100km", "").strip(),
        "consumption_source": form.get("consumption_source", "manual"),
    }
    try:
        if form.get("action") == "lookup":
            if not values["vehicle_make"] or not values["vehicle_model"]:
                raise VehicleDataError("Enter the vehicle make, model, and year before looking up efficiency.")
            if not values["model_year"].isdigit() or not 1886 <= int(values["model_year"]) <= 2100:
                raise VehicleDataError("Enter a valid model year before looking up efficiency.")
            consumption, source = lookup_efficiency(
                values["vehicle_make"], values["vehicle_model"], int(values["model_year"])
            )
            values["consumption_l_per_100km"] = str(consumption)
            values["consumption_source"] = source
            return _render_profile(
                request,
                None,
                identity,
                notice=f"Found {consumption:g} L/100 km from {source}. Save to add it to your profile.",
                values=values,
            )

        model_year = int(values["model_year"])
        tank_capacity = float(values["tank_capacity_l"])
        consumption = float(values["consumption_l_per_100km"])
        if not values["vehicle_make"] or not values["vehicle_model"]:
            raise ValueError("Enter the vehicle make and model.")
        if values["preferred_fuel"] not in FUEL_OPTIONS:
            raise ValueError("Choose one of the supported fuel types.")
        if not 1886 <= model_year <= 2100:
            raise ValueError("Enter a valid vehicle model year.")
        if not 1 <= tank_capacity <= 300:
            raise ValueError("Tank capacity must be between 1 and 300 litres.")
        if not 0.1 <= consumption <= 100:
            raise ValueError("Fuel consumption must be between 0.1 and 100 L/100 km.")

        save_vehicle_profile(
            {
                "user_id": identity["id"],
                "vehicle_make": values["vehicle_make"],
                "vehicle_model": values["vehicle_model"],
                "model_year": model_year,
                "preferred_fuel": values["preferred_fuel"],
                "tank_capacity_l": tank_capacity,
                "consumption_l_per_100km": consumption,
                "consumption_source": values["consumption_source"] or "manual",
            },
            request.session["access_token"],
        )
        return _redirect("/", message="Vehicle profile saved.")
    except (ValueError, VehicleDataError, SupabaseError) as error:
        return _render_profile(request, None, identity, error=str(error), values=values)


@app.get("/", response_class=HTMLResponse)
async def dashboard(
    request: Request,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    fuel: str | None = None,
):
    try:
        identity = _identity(request)
    except SupabaseError as error:
        request.session.clear()
        return _redirect("/account", error=str(error))
    if not identity:
        return _redirect("/account")
    try:
        profile = get_vehicle_profile(identity["id"], request.session["access_token"])
    except SupabaseError as error:
        return _redirect("/account", error=str(error))
    if not profile:
        return _redirect("/profile", message="Add your vehicle details to get started.")
    return _dashboard_context(request, identity, profile, lat, lng, fuel)


@app.post("/plan")
async def plan_trip(request: Request):
    try:
        identity = _identity(request)
    except SupabaseError as error:
        request.session.clear()
        return _redirect("/account", error=str(error))
    if not identity:
        return _redirect("/account")
    try:
        profile = get_vehicle_profile(identity["id"], request.session["access_token"])
    except SupabaseError as error:
        return _redirect("/account", error=str(error))
    if not profile:
        return _redirect("/profile", message="Add your vehicle details before planning a trip.")

    try:
        form = await _form_data(request)
        origin = form.get("origin", "").strip()
        destination = form.get("destination", "").strip()
        current_fuel = float(form.get("current_fuel_l", ""))
        tank_capacity = float(profile["tank_capacity_l"])
        consumption = float(profile["consumption_l_per_100km"])
        if not origin or not destination:
            raise RoutePlanningError("Enter both a starting point and a destination.")
        if not 0 <= current_fuel <= tank_capacity:
            raise RoutePlanningError(f"Fuel remaining must be between 0 and {tank_capacity:g} litres.")
        fuel_snapshot = fetch_fuel_data()
        stations = process_fuel_data(fuel_snapshot.to_fuelcheck_payload())
        result = plan_refuel(
            origin,
            destination,
            current_fuel,
            tank_capacity,
            consumption,
            profile["preferred_fuel"],
            stations,
        )
        result["fuel_type_label"] = FUEL_OPTIONS[profile["preferred_fuel"]]
        return _dashboard_context(
            request,
            identity,
            profile,
            fuel=profile["preferred_fuel"],
            route_plan=result,
            fuel_snapshot=fuel_snapshot,
            fetch_fuel=False,
        )
    except (ValueError, KeyError, RoutePlanningError, FuelAPIError) as error:
        return _dashboard_context(
            request,
            identity,
            profile,
            fuel=profile["preferred_fuel"],
            route_error=str(error),
            fetch_fuel=False,
        )


@app.get("/api/predict", include_in_schema=False)
@app.get("/api/forecast")
async def get_fuel_forecast(
    fueltype: Literal["U91", "E10", "P95", "P98", "DL", "PDL", "LPG", "E85"],
    region: Literal[
        "sydney_metro",
        "newcastle_hunter",
        "wollongong_illawarra",
        "regional_nsw",
    ],
    history_days: int = Query(90, ge=14, le=365),
):
    try:
        observations = get_daily_price_averages(fueltype, region, history_days)
    except SupabaseError as error:
        logger.error("Regional fuel price history unavailable: %s", error)
        raise HTTPException(
            status_code=503,
            detail="Regional fuel price history is temporarily unavailable.",
        ) from error
    return {
        "fuelType": fueltype,
        "region": region,
        "unit": "cents/L",
        "estimate": True,
        **forecast_prices(observations),
    }


@app.get("/api/fuel/prices/nearby")
async def nearby_fuel_prices(
    fueltype: Literal["U91", "E10", "P95", "P98", "DL", "PDL", "LPG", "E85"] = "U91",
    latitude: float = Query(..., ge=-90, le=90),
    longitude: float = Query(..., ge=-180, le=180),
    radius: int = Query(10, ge=1, le=100),
    sortby: Literal["Price", "Distance"] = "Price",
):
    try:
        snapshot = fetch_nearby_prices(fueltype, latitude, longitude, radius, sortby)
    except FuelAPIError as error:
        raise HTTPException(status_code=502, detail="Nearby fuel prices are unavailable.") from error
    return snapshot.to_public_payload()


@app.get("/api/fuel/prices/location")
async def fuel_prices_for_location(
    fueltype: Literal["U91", "E10", "P95", "P98", "DL", "PDL", "LPG", "E85"],
    namedlocation: str = Query(..., min_length=1, max_length=200),
    sortby: Literal["Price", "Distance"] = "Price",
    radius: int = Query(10, ge=1, le=100),
):
    try:
        snapshot = fetch_prices_for_location(fueltype, namedlocation, sortby)
    except FuelAPIError as error:
        raise HTTPException(status_code=502, detail="Fuel prices for this location are unavailable.") from error
    if snapshot.prices:
        return snapshot.to_public_payload()

    try:
        latitude, longitude = geocode_location(namedlocation)
    except RoutePlanningError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    try:
        nearby = fetch_nearby_prices(
            fueltype,
            latitude,
            longitude,
            radius,
            sortby,
        )
    except FuelAPIError as error:
        raise HTTPException(status_code=502, detail="Nearby fuel prices are unavailable.") from error
    result = nearby.to_public_payload()
    result["locationFallback"] = True
    result["notice"] = (
        f"FuelCheck returned no direct matches for {namedlocation}; showing stations "
        f"within {radius} km of the matched location."
    )
    return result


@app.get("/api/fuel/prices/station/{station_code}")
async def fuel_station_prices(station_code: str):
    try:
        return fetch_station_prices(station_code).to_public_payload()
    except FuelAPIError as error:
        raise HTTPException(status_code=502, detail="Station fuel prices are unavailable.") from error


@app.get("/api/fuel/reference")
async def fuel_reference_data():
    try:
        reference = fetch_reference_data()
    except FuelAPIError as error:
        raise HTTPException(status_code=502, detail="Fuel reference data is unavailable.") from error
    return reference.model_dump()


@app.get("/api/locations")
async def get_location_suggestions(request: Request, q: str = ""):
    query = q.strip()
    if len(query) < 3:
        return []
    if len(query) > 200:
        raise HTTPException(status_code=400, detail="Location search must be 200 characters or fewer.")
    try:
        identity = _identity(request)
    except SupabaseError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    if not identity:
        raise HTTPException(status_code=401, detail="Sign in to search locations.")
    try:
        return search_locations(query)
    except RoutePlanningError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@app.get("/api/cron/fuel-snapshot")
async def store_fuel_snapshot(request: Request):
    cron_secret = os.getenv("CRON_SECRET", "")
    if not cron_secret:
        raise HTTPException(status_code=503, detail="Scheduled fuel ingestion is not configured.")
    if not secrets.compare_digest(
        request.headers.get("authorization", ""),
        f"Bearer {cron_secret}",
    ):
        raise HTTPException(status_code=401, detail="Unauthorized.")

    try:
        snapshot = fetch_fuel_data(force_refresh=True)
    except FuelAPIError as error:
        logger.error("Scheduled FuelCheck fetch failed: %s", error)
        raise HTTPException(status_code=502, detail="FuelCheck snapshot could not be fetched.") from error
    if snapshot.stale:
        raise HTTPException(status_code=502, detail="A stale snapshot was not written.")
    try:
        station_count, price_count = save_fuel_snapshot(
            snapshot.station_rows(),
            snapshot.price_rows(),
        )
    except SupabaseError as error:
        logger.error("Scheduled fuel snapshot persistence failed: %s", error)
        raise HTTPException(status_code=503, detail="Fuel snapshot could not be persisted.") from error

    return {
        "stations_saved": station_count,
        "prices_saved": price_count,
        "fetched_at": snapshot.fetched_at.isoformat(),
    }
