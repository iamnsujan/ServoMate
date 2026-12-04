import math
import os
import threading
import time
from typing import Any

import requests

PHOTON_URL = "https://photon.komoot.io/api/"
OSRM_URL = os.getenv("OSRM_URL", "https://router.project-osrm.org")
USER_AGENT = os.getenv("APP_USER_AGENT", "ServoMate/1.0 (fuel route planning)")
FUEL_RESERVE_RATIO = 0.15
_geocoding_lock = threading.Lock()
_last_location_request = 0.0


class RoutePlanningError(Exception):
    pass


def _photon_features(query: str, limit: int) -> list[dict[str, Any]]:
    global _last_location_request
    with _geocoding_lock:
        wait_seconds = 1 - (time.monotonic() - _last_location_request)
        if wait_seconds > 0:
            time.sleep(wait_seconds)
        _last_location_request = time.monotonic()
        try:
            response = requests.get(
                PHOTON_URL,
                params={"q": query, "countrycode": "AU", "limit": limit, "lang": "en"},
                headers={"User-Agent": USER_AGENT},
                timeout=15,
            )
        except requests.RequestException as error:
            raise RoutePlanningError(f"Location search could not reach OpenStreetMap: {error}") from error
    if not response.ok:
        raise RoutePlanningError(f"Location search failed with HTTP {response.status_code}.")
    try:
        features = response.json().get("features")
        if not isinstance(features, list):
            raise ValueError("features must be a list")
    except (ValueError, AttributeError) as error:
        raise RoutePlanningError("OpenStreetMap returned an unreadable location result.") from error
    return features


def _australian_coordinates(feature: dict[str, Any]) -> tuple[float, float] | None:
    properties = feature.get("properties")
    geometry = feature.get("geometry")
    if not isinstance(properties, dict) or str(properties.get("countrycode", "")).upper() != "AU":
        return None
    coordinates = geometry.get("coordinates") if isinstance(geometry, dict) else None
    if not isinstance(coordinates, list) or len(coordinates) < 2:
        return None
    try:
        longitude, latitude = float(coordinates[0]), float(coordinates[1])
    except (TypeError, ValueError):
        return None
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        return None
    return latitude, longitude


def search_locations(query: str, limit: int = 5) -> list[str]:
    locations = []
    for feature in _photon_features(query, limit):
        if not isinstance(feature, dict):
            continue
        properties = feature.get("properties")
        if not isinstance(properties, dict) or _australian_coordinates(feature) is None:
            continue
        primary = properties.get("name") or " ".join(
            part for part in (properties.get("housenumber"), properties.get("street")) if part
        )
        if not primary:
            continue
        parts = [primary]
        for field in ("city", "district", "state", "postcode"):
            part = properties.get(field)
            if part and part not in parts:
                parts.append(part)
        parts.append("Australia")
        label = ", ".join(parts)
        if label not in locations:
            locations.append(label)
    return locations


def _geocode(address: str) -> tuple[float, float]:
    for feature in _photon_features(address, limit=1):
        if isinstance(feature, dict):
            coordinates = _australian_coordinates(feature)
            if coordinates is not None:
                return coordinates
    raise RoutePlanningError(f"Could not find an Australian address for '{address}'.")


def geocode_location(address: str) -> tuple[float, float]:
    return _geocode(address)


def _point_route_distance(
    latitude: float, longitude: float, route_coordinates: list[list[float]]
) -> tuple[float, float]:
    origin_latitude, origin_longitude = route_coordinates[0][1], route_coordinates[0][0]
    latitude_scale = 110.574
    longitude_scale = 111.32 * math.cos(math.radians(origin_latitude))

    def project(lon: float, lat: float) -> tuple[float, float]:
        return (
            (lon - origin_longitude) * longitude_scale,
            (lat - origin_latitude) * latitude_scale,
        )

    station_x, station_y = project(longitude, latitude)
    route_km = 0.0
    closest_distance = float("inf")
    along_route = 0.0
    for start, end in zip(route_coordinates, route_coordinates[1:]):
        start_x, start_y = project(start[0], start[1])
        end_x, end_y = project(end[0], end[1])
        dx, dy = end_x - start_x, end_y - start_y
        segment_length = math.hypot(dx, dy)
        if segment_length:
            fraction = max(
                0.0,
                min(1.0, ((station_x - start_x) * dx + (station_y - start_y) * dy) / segment_length**2),
            )
            distance = math.hypot(station_x - (start_x + fraction * dx), station_y - (start_y + fraction * dy))
            if distance < closest_distance:
                closest_distance = distance
                along_route = route_km + fraction * segment_length
            route_km += segment_length
    return along_route, closest_distance


def plan_refuel(
    origin: str,
    destination: str,
    current_fuel_l: float,
    tank_capacity_l: float,
    consumption_l_per_100km: float,
    fuel_type: str,
    stations: Any,
) -> dict[str, Any]:
    origin_lat, origin_lng = _geocode(origin)
    destination_lat, destination_lng = _geocode(destination)
    coordinates = f"{origin_lng},{origin_lat};{destination_lng},{destination_lat}"
    try:
        response = requests.get(
            f"{OSRM_URL}/route/v1/driving/{coordinates}",
            params={"overview": "full", "geometries": "geojson", "steps": "false"},
            timeout=20,
        )
    except requests.RequestException as error:
        raise RoutePlanningError(f"Route lookup could not reach the routing service: {error}") from error
    if not response.ok:
        raise RoutePlanningError(f"Route lookup failed with HTTP {response.status_code}.")
    try:
        route_data = response.json()
    except ValueError as error:
        raise RoutePlanningError("The routing service returned an unreadable result.") from error
    routes = route_data.get("routes", [])
    if route_data.get("code") != "Ok" or not routes:
        raise RoutePlanningError("No driving route could be found between those locations.")

    route = routes[0]
    route_coordinates = route["geometry"]["coordinates"]
    route_distance_km = float(route["distance"]) / 1000
    current_fuel_l = min(max(current_fuel_l, 0), tank_capacity_l)
    reachable_km = current_fuel_l / consumption_l_per_100km * 100 * (1 - FUEL_RESERVE_RATIO)

    matching = stations[stations["fueltype"] == fuel_type] if "fueltype" in stations.columns else stations.iloc[0:0]
    candidates = []
    for _, station in matching.iterrows():
        along_km, off_route_km = _point_route_distance(
            float(station["lat"]), float(station["lng"]), route_coordinates
        )
        distance_to_station = along_km + off_route_km
        if off_route_km > 5 or distance_to_station > reachable_km or along_km > route_distance_km:
            continue
        candidates.append(
            {
                "name": station.get("stationname", "Fuel station"),
                "brand": station.get("brand", ""),
                "price": float(station["price"]),
                "address": station.get("address", ""),
                "fuel_type": fuel_type,
                "distance_from_start_km": round(distance_to_station, 1),
                "detour_km": round(off_route_km * 2, 1),
                "fuel_remaining_at_station_l": round(
                    max(0, current_fuel_l - distance_to_station * consumption_l_per_100km / 100), 1
                ),
                "lat": float(station["lat"]),
                "lng": float(station["lng"]),
            }
        )

    candidates.sort(key=lambda station: (station["price"], station["detour_km"]))
    return {
        "origin": origin,
        "destination": destination,
        "distance_km": round(route_distance_km, 1),
        "duration_min": round(float(route["duration"]) / 60),
        "reachable_km": round(reachable_km, 1),
        "reserve_percent": round(FUEL_RESERVE_RATIO * 100),
        "recommendation": candidates[0] if candidates else None,
        "alternatives": candidates[:5],
    }
