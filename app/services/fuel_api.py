import os
import time
import datetime
import requests
from dotenv import load_dotenv

load_dotenv()

NSW_AUTH_HEADER = os.getenv("NSW_AUTH_HEADER")
NSW_FUEL_API_URL = os.getenv("NSW_FUEL_API_URL", "https://api.onegov.nsw.gov.au/FuelCheckApp/v1/fuel/prices")
NSW_TOKEN_URL = os.getenv("NSW_TOKEN_URL", "https://api.onegov.nsw.gov.au/oauth/client_credential/accesstoken?grant_type=client_credentials")

# In-memory caches for OAuth token and API responses
_token_cache = {
    "access_token": None,
    "api_key": None,
    "expires_at": 0.0
}

_data_cache = {
    "data": None,
    "expires_at": 0.0
}

CACHE_TTL_SECONDS = 300  # Cache live prices for 5 minutes

def get_access_token():
    """
    Obtains or reuses an OAuth Bearer token using NSW_AUTH_HEADER (Basic Auth).
    Caches token for the duration specified by the API (typically ~12 hours).
    """
    global _token_cache
    now = time.time()
    if _token_cache["access_token"] and now < _token_cache["expires_at"]:
        return _token_cache["access_token"], _token_cache["api_key"]

    if not NSW_AUTH_HEADER or "YOUR_BASE64_CREDENTIALS" in NSW_AUTH_HEADER:
        print("Warning: Valid NSW_AUTH_HEADER not configured.")
        return None, None

    try:
        res = requests.get(
            NSW_TOKEN_URL,
            headers={
                "content-type": "application/json",
                "authorization": NSW_AUTH_HEADER
            },
            timeout=10
        )
        res.raise_for_status()
        token_data = res.json()
        access_token = token_data.get("access_token")
        api_key = token_data.get("client_id")
        expires_in = int(token_data.get("expires_in", 43200))
        _token_cache["access_token"] = access_token
        _token_cache["api_key"] = api_key
        # Refresh 30 minutes before expiration
        _token_cache["expires_at"] = now + max(60, expires_in - 1800)
        return access_token, api_key
    except Exception as e:
        print(f"Error fetching NSW OAuth access token: {e}")
        return None, None

def fetch_fuel_data(force_refresh: bool = False):
    """
    Calls the live NSW FuelCheck API using Bearer token authentication.
    Caches responses for CACHE_TTL_SECONDS to optimize performance and prevent rate limiting.
    """
    global _data_cache
    now = time.time()
    if not force_refresh and _data_cache["data"] and now < _data_cache["expires_at"]:
        return _data_cache["data"]

    access_token, api_key = get_access_token()
    if not access_token:
        print("Warning: Could not obtain NSW access token. Falling back to dummy data.")
        return None

    headers = {
        "Authorization": f"Bearer {access_token}",
        "apikey": api_key,
        "transactionid": f"ServoMate_{int(now)}",
        "requesttimestamp": datetime.datetime.now().strftime("%d/%m/%Y %I:%M:%S %p"),
        "Content-Type": "application/json"
    }

    try:
        response = requests.get(NSW_FUEL_API_URL, headers=headers, timeout=15)
        response.raise_for_status()
        data = response.json()
        _data_cache["data"] = data
        _data_cache["expires_at"] = now + CACHE_TTL_SECONDS
        return data
    except requests.exceptions.RequestException as e:
        print(f"Error fetching live fuel data: {e}")
        # Return cached data if available, even if expired
        if _data_cache["data"]:
            return _data_cache["data"]
        return None

def get_dummy_data():
    """
    Dummy response for testing offline or without valid API credentials.
    """
    return {
        "prices": [
            {"stationcode": "1001", "fueltype": "U91", "price": 182.9, "lastupdated": "2023-11-01T10:00:00", "lat": -33.8688, "lng": 151.2093, "stationname": "Sydney CBD Station", "brand": "Brand A"},
            {"stationcode": "1002", "fueltype": "E10", "price": 179.5, "lastupdated": "2023-11-01T10:00:00", "lat": -33.8788, "lng": 151.2193, "stationname": "Surry Hills Station", "brand": "Brand B"},
            {"stationcode": "1003", "fueltype": "U91", "price": 189.9, "lastupdated": "2023-11-01T10:00:00", "lat": -33.8888, "lng": 151.1993, "stationname": "Newtown Station", "brand": "Brand C"},
            {"stationcode": "1004", "fueltype": "P98", "price": 205.9, "lastupdated": "2023-11-01T10:00:00", "lat": -33.8588, "lng": 151.2293, "stationname": "Bondi Station", "brand": "Brand D"},
            {"stationcode": "1005", "fueltype": "U91", "price": 181.5, "lastupdated": "2023-11-01T10:00:00", "lat": -33.8488, "lng": 151.2093, "stationname": "North Sydney Station", "brand": "Brand E"},
            {"stationcode": "1006", "fueltype": "U91", "price": 195.9, "lastupdated": "2023-11-01T10:00:00", "lat": -33.8988, "lng": 151.1893, "stationname": "Marrickville Station", "brand": "Brand F"},
            {"stationcode": "1007", "fueltype": "P95", "price": 191.5, "lastupdated": "2023-11-01T10:00:00", "lat": -33.8680, "lng": 151.2190, "stationname": "Haymarket Station", "brand": "Brand G"},
            {"stationcode": "1008", "fueltype": "DL", "price": 188.5, "lastupdated": "2023-11-01T10:00:00", "lat": -33.8580, "lng": 151.1990, "stationname": "Pyrmont Station", "brand": "Brand H"},
        ]
    }
