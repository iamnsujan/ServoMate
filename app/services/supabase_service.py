import os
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
