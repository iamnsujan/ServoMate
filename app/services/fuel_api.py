import json
import logging
import os
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from threading import Event
from typing import Any, Generic, TypeVar
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

load_dotenv()

logger = logging.getLogger(__name__)

NSW_API_BASE_URL = os.getenv("NSW_API_BASE_URL", "https://api.onegov.nsw.gov.au").rstrip("/")
NSW_AUTH_HEADER = os.getenv("NSW_AUTH_HEADER", "")
NSW_TOKEN_URL = f"{NSW_API_BASE_URL}/oauth/client_credential/accesstoken"

CACHE_TTL_SECONDS = 300
SNAPSHOT_CACHE_TTL_SECONDS = 600
REFERENCE_CACHE_TTL_SECONDS = 6 * 60 * 60
MAX_RETRIES = 3
MAX_STALE_SECONDS = 7 * 24 * 60 * 60
SYDNEY_TIMEZONE = ZoneInfo("Australia/Sydney")

FUEL_TYPE_NAMES = {
    "U91": "Unleaded 91",
    "E10": "Ethanol 94",
    "P95": "Premium 95",
    "P98": "Premium 98",
    "DL": "Diesel",
    "PDL": "Premium Diesel",
    "LPG": "LPG",
    "E85": "Ethanol 105",
}


class FuelAPIError(Exception):
    """Raised when FuelCheck cannot provide a valid response."""


class FuelLocation(BaseModel):
    model_config = ConfigDict(extra="ignore")

    latitude: float
    longitude: float

    @field_validator("latitude")
    @classmethod
    def validate_latitude(cls, value: float) -> float:
        if not -90 <= value <= 90:
            raise ValueError("latitude must be between -90 and 90")
        return value

    @field_validator("longitude")
    @classmethod
    def validate_longitude(cls, value: float) -> float:
        if not -180 <= value <= 180:
            raise ValueError("longitude must be between -180 and 180")
        return value


class FuelStationRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    code: str | int
    name: str = Field(min_length=1)
    brand: str | None = None
    address: str | None = None
    location: FuelLocation
    stationid: str | int | None = None
    state: str | None = None
    suburb: str | None = None
    postcode: str | None = None


class FuelPriceRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    stationcode: str | int | None = None
    fueltype: str = Field(min_length=1)
    price: float = Field(allow_inf_nan=False, le=1000)
    lastupdated: str = Field(min_length=1)
    priceunit: str | None = None
    state: str | None = None


class FuelCheckResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    stations: list[FuelStationRecord]
    prices: list[FuelPriceRecord]


ReferenceItem = TypeVar("ReferenceItem", bound=BaseModel)


class ReferenceItems(BaseModel, Generic[ReferenceItem]):
    model_config = ConfigDict(extra="ignore")

    items: list[ReferenceItem]


class FuelBrandRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    state: str | None = None


class FuelTypeRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    code: str
    name: str
    state: str | None = None


class FuelSortFieldRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    code: str
    name: str


class FuelTrendPeriodRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    period: str
    description: str


class FuelCheckReferenceResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    stations: ReferenceItems[FuelStationRecord]
    brands: ReferenceItems[FuelBrandRecord]
    fueltypes: ReferenceItems[FuelTypeRecord]
    sortfields: ReferenceItems[FuelSortFieldRecord]
    trendperiods: ReferenceItems[FuelTrendPeriodRecord]


@dataclass(frozen=True)
class Station:
    id: str
    name: str
    brand: str | None
    address: str | None
    suburb: str | None
    postcode: str | None
    lat: float
    lng: float


@dataclass(frozen=True)
class Price:
    station_id: str
    fuel_type: str
    cents: float
    updated_at: datetime


@dataclass(frozen=True)
class FuelPriceList:
    prices: tuple[Price, ...]
    fetched_at: datetime
    stale: bool = False

    def to_public_payload(self) -> dict[str, Any]:
        return {
            "prices": [
                {
                    "stationId": price.station_id,
                    "fuelType": price.fuel_type,
                    "cents": price.cents,
                    "updatedAt": price.updated_at.isoformat(),
                }
                for price in self.prices
            ],
            "fetchedAt": self.fetched_at.isoformat(),
            "ageMinutes": max(
                0,
                int(
                    (datetime.now(SYDNEY_TIMEZONE) - self.fetched_at).total_seconds()
                    // 60
                ),
            ),
            "stale": self.stale,
        }


@dataclass(frozen=True)
class FuelDataSnapshot:
    stations: tuple[Station, ...]
    prices: tuple[Price, ...]
    fetched_at: datetime
    stale: bool = False
    error: str | None = None

    def to_fuelcheck_payload(self) -> dict[str, Any]:
        return {
            "stations": [
                {
                    "code": station.id,
                    "name": station.name,
                    "brand": station.brand,
                    "address": station.address,
                    "location": {
                        "latitude": station.lat,
                        "longitude": station.lng,
                    },
                }
                for station in self.stations
            ],
            "prices": [
                {
                    "stationcode": price.station_id,
                    "fueltype": price.fuel_type,
                    "price": price.cents,
                    "lastupdated": price.updated_at.strftime("%d/%m/%Y %H:%M:%S"),
                }
                for price in self.prices
            ],
        }

    def station_rows(self) -> list[dict[str, Any]]:
        return [
            {
                "id": station.id,
                "name": station.name,
                "brand": station.brand,
                "address": station.address,
                "suburb": station.suburb,
                "postcode": station.postcode,
                "lat": station.lat,
                "lng": station.lng,
            }
            for station in self.stations
        ]

    def price_rows(self) -> list[dict[str, Any]]:
        return [
            {
                "station_id": price.station_id,
                "fuel_type": price.fuel_type,
                "price": price.cents,
                "observed_at": self.fetched_at.isoformat(),
                "provider_updated_at": price.updated_at.isoformat(),
            }
            for price in self.prices
        ]

    def to_public_payload(self) -> dict[str, Any]:
        return {
            "stations": self.station_rows(),
            "prices": [
                {
                    "stationId": price.station_id,
                    "fuelType": price.fuel_type,
                    "cents": price.cents,
                    "updatedAt": price.updated_at.isoformat(),
                }
                for price in self.prices
            ],
            "fetchedAt": self.fetched_at.isoformat(),
            "ageMinutes": max(
                0,
                int(
                    (datetime.now(SYDNEY_TIMEZONE) - self.fetched_at).total_seconds()
                    // 60
                ),
            ),
            "stale": self.stale,
        }

    @property
    def age_minutes(self) -> int:
        return max(0, int((datetime.now(SYDNEY_TIMEZONE) - self.fetched_at).total_seconds() // 60))


@dataclass(frozen=True)
class _CacheEntry:
    value: Any
    fetched_at: datetime
    expires_at: float


_token_lock = threading.Lock()
_token_cache: dict[str, Any] = {"access_token": None, "api_key": None, "expires_at": 0.0}
_cache_lock = threading.Lock()
_response_cache: dict[str, _CacheEntry] = {}
_inflight: dict[str, Event] = {}
_request_errors: dict[str, FuelAPIError] = {}


def _request_with_retries(
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    params: dict[str, str] | None = None,
    json_body: dict[str, Any] | None = None,
) -> Any:
    last_error: FuelAPIError | None = None
    for attempt in range(MAX_RETRIES):
        try:
            response = requests.request(
                method,
                url,
                headers=headers,
                params=params,
                json=json_body,
                timeout=20,
            )
        except requests.RequestException as error:
            last_error = FuelAPIError(f"FuelCheck request failed ({type(error).__name__}).")
            retry = True
        else:
            if response.status_code == 429 or response.status_code >= 500:
                last_error = FuelAPIError(f"FuelCheck returned HTTP {response.status_code}.")
                retry = True
            elif not response.ok:
                raise FuelAPIError(f"FuelCheck returned HTTP {response.status_code}.")
            else:
                try:
                    return response.json()
                except ValueError as error:
                    raise FuelAPIError("FuelCheck returned invalid JSON.") from error

        if not retry or attempt == MAX_RETRIES - 1:
            break
        time.sleep(0.25 * (2**attempt))

    if last_error is None:
        raise FuelAPIError("FuelCheck request failed.")
    raise last_error


def _get_access_token() -> tuple[str, str]:
    now = time.time()
    with _token_lock:
        if _token_cache["access_token"] and now < _token_cache["expires_at"]:
            return _token_cache["access_token"], _token_cache["api_key"]

        if not NSW_AUTH_HEADER or "YOUR_BASE64_CREDENTIALS" in NSW_AUTH_HEADER:
            raise FuelAPIError("FuelCheck credentials are not configured.")

        token_data = _request_with_retries(
            "GET",
            NSW_TOKEN_URL,
            params={"grant_type": "client_credentials"},
            headers={
                "Authorization": NSW_AUTH_HEADER,
                "Content-Type": "application/json",
            },
        )
        if not isinstance(token_data, dict):
            raise FuelAPIError("FuelCheck returned an invalid token response.")

        access_token = token_data.get("access_token")
        api_key = token_data.get("client_id")
        try:
            expires_in = int(token_data["expires_in"])
        except (KeyError, TypeError, ValueError) as error:
            raise FuelAPIError("FuelCheck token response has no valid expiry.") from error
        if not isinstance(access_token, str) or not access_token or not isinstance(api_key, str) or not api_key:
            raise FuelAPIError("FuelCheck token response is missing credentials.")

        _token_cache.update(
            access_token=access_token,
            api_key=api_key,
            expires_at=now + max(60, expires_in - 300),
        )
        return access_token, api_key


def _api_headers() -> dict[str, str]:
    access_token, api_key = _get_access_token()
    now = datetime.now(SYDNEY_TIMEZONE)
    return {
        "Authorization": f"Bearer {access_token}",
        "apikey": api_key,
        "transactionid": f"ServoMate-{uuid.uuid4().hex}",
        "requesttimestamp": now.strftime("%d/%m/%Y %I:%M:%S %p"),
        "Content-Type": "application/json",
    }


def _cache_key(method: str, path: str, payload: dict[str, Any] | None) -> str:
    return f"{method}:{path}:{json.dumps(payload or {}, sort_keys=True, separators=(',', ':'))}"


def _cached_api_json(
    method: str,
    path: str,
    *,
    payload: dict[str, Any] | None = None,
    ttl_seconds: int,
    force_refresh: bool = False,
) -> tuple[Any, datetime, bool, str | None]:
    key = _cache_key(method, path, payload)
    now = time.monotonic()
    with _cache_lock:
        entry = _response_cache.get(key)
        if not force_refresh and entry and now < entry.expires_at:
            return entry.value, entry.fetched_at, False, None
        event = _inflight.get(key)
        is_leader = event is None
        if is_leader:
            event = Event()
            _inflight[key] = event

    if not is_leader:
        event.wait(timeout=45)
        with _cache_lock:
            entry = _response_cache.get(key)
            error = _request_errors.get(key)
            if entry:
                age = (datetime.now(SYDNEY_TIMEZONE) - entry.fetched_at).total_seconds()
                stale = age > ttl_seconds
                if not stale or age <= MAX_STALE_SECONDS:
                    return entry.value, entry.fetched_at, stale, str(error) if stale and error else None
            if error:
                raise FuelAPIError(str(error)) from error
        raise FuelAPIError("FuelCheck request is still in progress.")

    try:
        data = _request_with_retries(
            method,
            f"{NSW_API_BASE_URL}/{path.lstrip('/')}",
            headers=_api_headers(),
            json_body=payload,
        )
    except FuelAPIError as error:
        with _cache_lock:
            entry = _response_cache.get(key)
            _request_errors[key] = error
            if entry:
                age = (datetime.now(SYDNEY_TIMEZONE) - entry.fetched_at).total_seconds()
                if age <= MAX_STALE_SECONDS:
                    logger.warning("FuelCheck request failed; serving cached data (%s).", error)
                    return entry.value, entry.fetched_at, True, str(error)
        raise
    else:
        fetched_at = datetime.now(SYDNEY_TIMEZONE)
        with _cache_lock:
            _response_cache[key] = _CacheEntry(
                value=data,
                fetched_at=fetched_at,
                expires_at=time.monotonic() + ttl_seconds,
            )
            _request_errors.pop(key, None)
        return data, fetched_at, False, None
    finally:
        with _cache_lock:
            completed_event = _inflight.pop(key, None)
            if completed_event:
                completed_event.set()


def _parse_updated_at(value: str) -> datetime:
    formats = ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %I:%M:%S %p", "%Y-%m-%d %H:%M:%S")
    for date_format in formats:
        try:
            return datetime.strptime(value, date_format).replace(tzinfo=SYDNEY_TIMEZONE)
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise FuelAPIError("FuelCheck returned an invalid price timestamp.") from error
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=SYDNEY_TIMEZONE)
    return parsed.astimezone(SYDNEY_TIMEZONE)


def normalize_fuel_data(data: Any, fetched_at: datetime | None = None) -> FuelDataSnapshot:
    try:
        response = FuelCheckResponse.model_validate(data)
    except ValidationError as error:
        raise FuelAPIError("FuelCheck returned data that did not match the expected schema.") from error

    stations_by_id: dict[str, Station] = {}
    for record in response.stations:
        if record.state and record.state != "NSW":
            continue
        station_id = str(record.code)
        stations_by_id[station_id] = Station(
            id=station_id,
            name=record.name,
            brand=record.brand,
            address=record.address,
            suburb=record.suburb,
            postcode=record.postcode,
            lat=record.location.latitude,
            lng=record.location.longitude,
        )

    prices: list[Price] = []
    skipped_price_count = 0
    for record in response.prices:
        if record.state and record.state != "NSW":
            continue
        if record.price <= 0:
            skipped_price_count += 1
            continue
        if record.stationcode is None:
            raise FuelAPIError("FuelCheck returned a price without a station code.")
        station_id = str(record.stationcode)
        if station_id not in stations_by_id:
            raise FuelAPIError("FuelCheck returned a price for an unknown station.")
        prices.append(
            Price(
                station_id=station_id,
                fuel_type=record.fueltype,
                cents=record.price,
                updated_at=_parse_updated_at(record.lastupdated),
            )
        )
    if skipped_price_count:
        logger.warning(
            "FuelCheck returned %s non-positive prices; records were ignored.",
            skipped_price_count,
        )

    return FuelDataSnapshot(
        stations=tuple(stations_by_id.values()),
        prices=tuple(prices),
        fetched_at=fetched_at or datetime.now(SYDNEY_TIMEZONE),
    )


def _snapshot_from_cache(
    path: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    ttl_seconds: int = SNAPSHOT_CACHE_TTL_SECONDS,
    force_refresh: bool = False,
) -> FuelDataSnapshot:
    data, fetched_at, stale, error = _cached_api_json(
        method,
        path,
        payload=payload,
        ttl_seconds=ttl_seconds,
        force_refresh=force_refresh,
    )
    snapshot = normalize_fuel_data(data, fetched_at)
    if not stale:
        return snapshot
    return FuelDataSnapshot(
        stations=snapshot.stations,
        prices=snapshot.prices,
        fetched_at=snapshot.fetched_at,
        stale=True,
        error=error,
    )


def fetch_fuel_data(force_refresh: bool = False) -> FuelDataSnapshot:
    return _snapshot_from_cache(
        "/FuelPriceCheck/v2/fuel/prices",
        ttl_seconds=SNAPSHOT_CACHE_TTL_SECONDS,
        force_refresh=force_refresh,
    )


def fetch_nearby_prices(
    fuel_type: str,
    latitude: float,
    longitude: float,
    radius: int,
    sort_by: str = "Price",
) -> FuelDataSnapshot:
    if fuel_type not in FUEL_TYPE_NAMES:
        raise FuelAPIError("Unsupported fuel type.")
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        raise FuelAPIError("Coordinates are outside valid geographic bounds.")
    if not 1 <= radius <= 100:
        raise FuelAPIError("Search radius must be between 1 and 100 kilometres.")
    if sort_by not in ("Price", "Distance"):
        raise FuelAPIError("Unsupported FuelCheck sort field.")

    payload = {
        "fueltype": fuel_type,
        "latitude": str(latitude),
        "longitude": str(longitude),
        "radius": str(radius),
        "sortby": sort_by,
        "sortascending": "true",
    }
    return _snapshot_from_cache(
        "/FuelPriceCheck/v2/fuel/prices/nearby",
        method="POST",
        payload=payload,
        ttl_seconds=CACHE_TTL_SECONDS,
    )


def fetch_prices_for_location(
    fuel_type: str,
    named_location: str,
    sort_by: str = "Price",
) -> FuelDataSnapshot:
    if fuel_type not in FUEL_TYPE_NAMES:
        raise FuelAPIError("Unsupported fuel type.")
    location = named_location.strip()
    if not location or len(location) > 200:
        raise FuelAPIError("Location must be between 1 and 200 characters.")
    if sort_by not in ("Price", "Distance"):
        raise FuelAPIError("Unsupported FuelCheck sort field.")

    payload = {
        "fueltype": fuel_type,
        "brand": [],
        "namedlocation": location,
        "sortby": sort_by,
        "sortascending": "true",
    }
    return _snapshot_from_cache(
        "/FuelPriceCheck/v2/fuel/prices/location",
        method="POST",
        payload=payload,
        ttl_seconds=CACHE_TTL_SECONDS,
    )


def fetch_station_prices(station_code: str) -> FuelPriceList:
    if not station_code.isdigit() or len(station_code) > 20:
        raise FuelAPIError("Invalid FuelCheck station code.")
    path = f"/FuelPriceCheck/v2/fuel/prices/station/{station_code}"
    data, fetched_at, stale, _ = _cached_api_json(
        "GET",
        path,
        ttl_seconds=CACHE_TTL_SECONDS,
    )
    try:
        records = [FuelPriceRecord.model_validate(record) for record in data["prices"]]
        skipped_price_count = sum(record.price <= 0 for record in records)
        if skipped_price_count:
            logger.warning(
                "FuelCheck returned %s non-positive station prices; records were ignored.",
                skipped_price_count,
            )
        prices = [
            Price(
                station_id=station_code,
                fuel_type=record.fueltype,
                cents=record.price,
                updated_at=_parse_updated_at(record.lastupdated),
            )
            for record in records
            if record.price > 0
        ]
        return FuelPriceList(
            prices=tuple(prices),
            fetched_at=fetched_at,
            stale=stale,
        )
    except (KeyError, TypeError, ValidationError) as error:
        raise FuelAPIError("FuelCheck returned invalid station price data.") from error


def fetch_reference_data(force_refresh: bool = False) -> FuelCheckReferenceResponse:
    data, _, _, _ = _cached_api_json(
        "GET",
        "/FuelCheckRefData/v2/fuel/lovs",
        ttl_seconds=REFERENCE_CACHE_TTL_SECONDS,
        force_refresh=force_refresh,
    )
    try:
        reference = FuelCheckReferenceResponse.model_validate(data)
    except ValidationError as error:
        raise FuelAPIError("FuelCheck returned invalid reference data.") from error
    return reference.model_copy(
        update={
            "stations": reference.stations.model_copy(
                update={
                    "items": [
                        station
                        for station in reference.stations.items
                        if station.state in (None, "NSW")
                    ]
                }
            ),
            "brands": reference.brands.model_copy(
                update={
                    "items": [
                        brand
                        for brand in reference.brands.items
                        if brand.state in (None, "NSW")
                    ]
                }
            ),
            "fueltypes": reference.fueltypes.model_copy(
                update={
                    "items": [
                        fuel_type
                        for fuel_type in reference.fueltypes.items
                        if fuel_type.state in (None, "NSW")
                    ]
                }
            ),
        }
    )


def fuel_type_name(code: str) -> str:
    return FUEL_TYPE_NAMES.get(code, code)
