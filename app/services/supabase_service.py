import math
import os
from datetime import date
from typing import Any

import requests

SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY") or os.getenv("SUPABASE_PUBLISHABLE_KEY", "")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")


class SupabaseError(Exception):
    pass


def _require_auth_config() -> None:
    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        raise SupabaseError("Supabase is not configured. Set SUPABASE_URL and SUPABASE_ANON_KEY.")


def _response_json(response: requests.Response) -> Any:
    try:
        body = response.json()
    except ValueError:
        body = {}
    if not response.ok:
        message = None
        if isinstance(body, dict):
            message = body.get("msg") or body.get("message") or body.get("error_description") or body.get("error")
        raise SupabaseError(message or f"Supabase request failed with HTTP {response.status_code}.")
    return body


def _auth_headers(access_token: str | None = None) -> dict[str, str]:
    _require_auth_config()
    return {
        "apikey": SUPABASE_ANON_KEY,
        "Authorization": f"Bearer {access_token or SUPABASE_ANON_KEY}",
        "Content-Type": "application/json",
    }


def sign_up(email: str, password: str) -> dict[str, Any]:
    response = requests.post(
        f"{SUPABASE_URL}/auth/v1/signup",
        headers=_auth_headers(),
        json={"email": email, "password": password},
        timeout=15,
    )
    return _response_json(response)


def sign_in(email: str, password: str) -> dict[str, Any]:
    response = requests.post(
        f"{SUPABASE_URL}/auth/v1/token?grant_type=password",
        headers=_auth_headers(),
        json={"email": email, "password": password},
        timeout=15,
    )
    return _response_json(response)


def refresh_session(refresh_token: str) -> dict[str, Any]:
    response = requests.post(
        f"{SUPABASE_URL}/auth/v1/token?grant_type=refresh_token",
        headers=_auth_headers(),
        json={"refresh_token": refresh_token},
        timeout=15,
    )
    return _response_json(response)


def sign_out(access_token: str) -> None:
    response = requests.post(
        f"{SUPABASE_URL}/auth/v1/logout",
        headers=_auth_headers(access_token),
        timeout=15,
    )
    _response_json(response)


def get_vehicle_profile(user_id: str, access_token: str) -> dict[str, Any] | None:
    response = requests.get(
        f"{SUPABASE_URL}/rest/v1/vehicle_profiles",
        headers=_auth_headers(access_token),
        params={"user_id": f"eq.{user_id}", "select": "*", "limit": "1"},
        timeout=15,
    )
    rows = _response_json(response)
    return rows[0] if rows else None


def save_vehicle_profile(profile: dict[str, Any], access_token: str) -> None:
    response = requests.post(
        f"{SUPABASE_URL}/rest/v1/vehicle_profiles",
        headers={
            **_auth_headers(access_token),
            "Prefer": "resolution=merge-duplicates,return=minimal",
        },
        params={"on_conflict": "user_id"},
        json=profile,
        timeout=15,
    )
    _response_json(response)


def get_cached_efficiency(make: str, model: str, year: int) -> dict[str, Any] | None:
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        return None
    response = requests.get(
        f"{SUPABASE_URL}/rest/v1/vehicle_efficiency_cache",
        headers={
            "apikey": SUPABASE_SERVICE_ROLE_KEY,
            "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
        },
        params={
            "make": f"eq.{make.lower()}",
            "model": f"eq.{model.lower()}",
            "model_year": f"eq.{year}",
            "select": "consumption_l_per_100km,source",
            "limit": "1",
        },
        timeout=15,
    )
    rows = _response_json(response)
    return rows[0] if rows else None


def cache_efficiency(make: str, model: str, year: int, consumption: float, source: str) -> None:
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        raise SupabaseError("Set SUPABASE_SERVICE_ROLE_KEY to save vehicle reference data.")
    response = requests.post(
        f"{SUPABASE_URL}/rest/v1/vehicle_efficiency_cache",
        headers={
            "apikey": SUPABASE_SERVICE_ROLE_KEY,
            "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
            "Content-Type": "application/json",
            "Prefer": "resolution=merge-duplicates,return=minimal",
        },
        params={"on_conflict": "make,model,model_year"},
        json={
            "make": make.lower(),
            "model": model.lower(),
            "model_year": year,
            "consumption_l_per_100km": consumption,
            "source": source,
        },
        timeout=15,
    )
    _response_json(response)


def _service_headers() -> dict[str, str]:
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        raise SupabaseError(
            "Fuel price persistence requires SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY."
        )
    return {
        "apikey": SUPABASE_SERVICE_ROLE_KEY,
        "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }


def _upsert_service_rows(table: str, rows: list[dict[str, Any]], conflict: str) -> None:
    headers = _service_headers()
    for start in range(0, len(rows), 500):
        try:
            response = requests.post(
                f"{SUPABASE_URL}/rest/v1/{table}",
                headers=headers,
                params={"on_conflict": conflict},
                json=rows[start : start + 500],
                timeout=30,
            )
        except requests.RequestException as error:
            raise SupabaseError(f"Supabase could not save {table} rows.") from error
        _response_json(response)


def save_fuel_snapshot(
    stations: list[dict[str, Any]],
    prices: list[dict[str, Any]],
) -> tuple[int, int]:
    if not stations or not prices:
        raise SupabaseError("FuelCheck snapshot contained no stations or prices to save.")
    _upsert_service_rows("stations", stations, "id")
    _upsert_service_rows(
        "price_snapshots",
        prices,
        "station_id,fuel_type,observed_at",
    )
    return len(stations), len(prices)


def get_daily_price_averages(
    fuel_type: str,
    region: str,
    days: int = 90,
) -> list[tuple[date, float]]:
    _require_auth_config()
    try:
        response = requests.post(
            f"{SUPABASE_URL}/rest/v1/rpc/get_daily_fuel_averages",
            headers=_auth_headers(),
            json={
                "p_fuel_type": fuel_type,
                "p_region": region,
                "p_days": days,
            },
            timeout=20,
        )
    except requests.RequestException as error:
        raise SupabaseError("Supabase could not load regional fuel price history.") from error
    rows = _response_json(response)
    if not isinstance(rows, list):
        raise SupabaseError("Supabase returned an invalid regional price history.")

    averages = []
    for row in rows:
        if not isinstance(row, dict):
            raise SupabaseError("Supabase returned an invalid regional price history row.")
        try:
            observed_day = date.fromisoformat(row["observed_day"])
            average_cents = float(row["average_cents"])
        except (KeyError, TypeError, ValueError) as error:
            raise SupabaseError("Supabase returned an invalid regional price history row.") from error
        if not math.isfinite(average_cents) or average_cents <= 0:
            raise SupabaseError("Supabase returned a non-positive regional price average.")
        averages.append((observed_day, average_cents))
    return averages
