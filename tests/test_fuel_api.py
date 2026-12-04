import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Event
from unittest.mock import Mock, patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.services.fuel_api import (
    FuelAPIError,
    FuelCheckReferenceResponse,
    _cached_api_json,
    _request_with_retries,
    fetch_nearby_prices,
    fetch_prices_for_location,
    fetch_reference_data,
    fetch_station_prices,
    normalize_fuel_data,
)


SYDNEY = ZoneInfo("Australia/Sydney")


def nearby_fixture():
    return {
        "stations": [
            {
                "code": "301",
                "name": "Fixture Service Station",
                "brand": "Example",
                "address": "10 Example Road",
                "location": {"latitude": -33.8, "longitude": 151.2},
                "stationid": "fixture-station-id",
                "state": "NSW",
            }
        ],
        "prices": [
            {
                "stationcode": "301",
                "fueltype": "U91",
                "price": 180.5,
                "lastupdated": "04/12/2026 10:15:00",
                "priceunit": "c/L",
                "state": "NSW",
            }
        ],
    }


class FuelDataNormalizationTests(unittest.TestCase):
    def test_normalizes_provider_records_to_internal_station_and_price(self):
        snapshot = normalize_fuel_data(nearby_fixture())

        self.assertEqual(snapshot.stations[0].id, "301")
        self.assertEqual(snapshot.stations[0].lat, -33.8)
        self.assertEqual(snapshot.stations[0].suburb, None)
        self.assertEqual(snapshot.prices[0].station_id, "301")
        self.assertEqual(snapshot.prices[0].fuel_type, "U91")
        self.assertEqual(snapshot.prices[0].cents, 180.5)
        self.assertEqual(
            snapshot.prices[0].updated_at,
            datetime(2026, 12, 4, 10, 15, tzinfo=SYDNEY),
        )
        snapshot_rows = snapshot.price_rows()
        self.assertEqual(snapshot_rows[0]["observed_at"], snapshot.fetched_at.isoformat())
        self.assertEqual(
            snapshot_rows[0]["provider_updated_at"],
            snapshot.prices[0].updated_at.isoformat(),
        )
        self.assertEqual(snapshot.to_fuelcheck_payload()["prices"][0]["price"], 180.5)

    def test_rejects_invalid_coordinates_and_prices_for_unknown_stations(self):
        invalid_coordinates = nearby_fixture()
        invalid_coordinates["stations"][0]["location"]["latitude"] = 91
        with self.assertRaises(FuelAPIError):
            normalize_fuel_data(invalid_coordinates)

        unknown_station = nearby_fixture()
        unknown_station["prices"][0]["stationcode"] = "999"
        with self.assertRaisesRegex(FuelAPIError, "unknown station"):
            normalize_fuel_data(unknown_station)

    def test_excludes_tasmania_records_from_nsw_snapshot(self):
        tas_station = {
            "code": "401",
            "name": "Tasmania fixture",
            "brand": "Example",
            "address": "Example Road",
            "location": {"latitude": -42.8, "longitude": 147.3},
            "state": "TAS",
        }
        tas_price = {
            "stationcode": "401",
            "fueltype": "U91",
            "price": 181.0,
            "lastupdated": "04/12/2026 10:15:00",
            "state": "TAS",
        }
        payload = nearby_fixture()
        payload["stations"].append(tas_station)
        payload["prices"].append(tas_price)

        snapshot = normalize_fuel_data(payload)

        self.assertEqual([station.id for station in snapshot.stations], ["301"])
        self.assertEqual([price.station_id for price in snapshot.prices], ["301"])

    def test_skips_zero_price_records_without_treating_snapshot_as_invalid(self):
        payload = nearby_fixture()
        payload["prices"].append(
            {
                "stationcode": "301",
                "fueltype": "E10",
                "price": 0,
                "lastupdated": "04/12/2026 10:15:00",
                "state": "NSW",
            }
        )

        with self.assertLogs("app.services.fuel_api", level="WARNING"):
            snapshot = normalize_fuel_data(payload)

        self.assertEqual(len(snapshot.prices), 1)

    def test_validates_reference_data_items(self):
        reference = FuelCheckReferenceResponse.model_validate(
            {
                "stations": {"items": [nearby_fixture()["stations"][0]]},
                "brands": {"items": [{"name": "Example", "state": "NSW"}]},
                "fueltypes": {"items": [{"code": "U91", "name": "Unleaded 91", "state": "NSW"}]},
                "sortfields": {"items": [{"code": "Price", "name": "Sort by price"}]},
                "trendperiods": {"items": [{"period": "Day", "description": "Daily"}]},
            }
        )

        self.assertEqual(reference.fueltypes.items[0].code, "U91")

    @patch("app.services.fuel_api._cached_api_json")
    def test_reference_data_only_exposes_nsw_station_and_fuel_metadata(self, cached_request):
        tas_station = {
            **nearby_fixture()["stations"][0],
            "code": "401",
            "state": "TAS",
        }
        cached_request.return_value = (
            {
                "stations": {
                    "items": [nearby_fixture()["stations"][0], tas_station]
                },
                "brands": {
                    "items": [
                        {"name": "Example", "state": "NSW"},
                        {"name": "Tas Brand", "state": "TAS"},
                    ]
                },
                "fueltypes": {
                    "items": [
                        {"code": "U91", "name": "Unleaded 91", "state": "NSW"},
                        {"code": "TAS91", "name": "Tas fuel", "state": "TAS"},
                    ]
                },
                "sortfields": {"items": [{"code": "Price", "name": "Price"}]},
                "trendperiods": {"items": [{"period": "Day", "description": "Daily"}]},
            },
            datetime.now(SYDNEY),
            False,
            None,
        )

        reference = fetch_reference_data()

        self.assertEqual([station.code for station in reference.stations.items], ["301"])
        self.assertEqual([brand.name for brand in reference.brands.items], ["Example"])
        self.assertEqual([fuel.code for fuel in reference.fueltypes.items], ["U91"])

    def test_station_price_response_uses_requested_station_code(self):
        response = {
            "prices": [
                {
                    "fueltype": "U91",
                    "price": 180.5,
                    "lastupdated": "04/12/2026 10:15:00",
                }
            ]
        }
        with patch(
            "app.services.fuel_api._cached_api_json",
            return_value=(response, datetime.now(SYDNEY), False, None),
        ):
            result = fetch_station_prices("301")

        self.assertEqual(result.prices[0].station_id, "301")
        self.assertEqual(result.prices[0].cents, 180.5)

    @patch("app.services.fuel_api._cached_api_json")
    def test_nearby_request_uses_provider_radius_and_sort_values(self, cached_request):
        cached_request.return_value = (
            nearby_fixture(),
            datetime.now(SYDNEY),
            False,
            None,
        )

        fetch_nearby_prices("U91", -33.8, 151.2, 10, "Price")

        payload = cached_request.call_args.kwargs["payload"]
        self.assertEqual(payload["latitude"], "-33.8")
        self.assertEqual(payload["longitude"], "151.2")
        self.assertEqual(payload["radius"], "10")
        self.assertEqual(payload["sortby"], "Price")
        self.assertEqual(payload["fueltype"], "U91")

    @patch("app.services.fuel_api._cached_api_json")
    def test_location_request_uses_named_location_body(self, cached_request):
        cached_request.return_value = (
            nearby_fixture(),
            datetime.now(SYDNEY),
            False,
            None,
        )

        fetch_prices_for_location("U91", "Sydney")

        self.assertEqual(
            cached_request.call_args.kwargs["payload"],
            {
                "fueltype": "U91",
                "brand": [],
                "namedlocation": "Sydney",
                "sortby": "Price",
                "sortascending": "true",
            },
        )

    def test_coalesces_concurrent_requests_for_the_same_response(self):
        path = f"/test/inflight/{uuid4().hex}"
        started = Event()
        release = Event()

        def delayed_response(*args, **kwargs):
            started.set()
            release.wait(timeout=2)
            return nearby_fixture()

        with (
            patch("app.services.fuel_api._api_headers", return_value={}),
            patch(
                "app.services.fuel_api._request_with_retries",
                side_effect=delayed_response,
            ) as request,
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            first = pool.submit(_cached_api_json, "GET", path, ttl_seconds=300)
            self.assertTrue(started.wait(timeout=2))
            second = pool.submit(_cached_api_json, "GET", path, ttl_seconds=300)
            release.set()
            first.result(timeout=3)
            second.result(timeout=3)

        self.assertEqual(request.call_count, 1)

    @patch("app.services.fuel_api.time.sleep")
    @patch("app.services.fuel_api.requests.request")
    def test_retries_server_errors_with_exponential_backoff(self, request, sleep):
        unavailable = Mock(ok=False, status_code=503)
        recovered = Mock(ok=True, status_code=200)
        recovered.json.return_value = {"stations": [], "prices": []}
        request.side_effect = [unavailable, recovered]

        result = _request_with_retries("GET", "https://fuel.example", headers={})

        self.assertEqual(result, {"stations": [], "prices": []})
        self.assertEqual(request.call_count, 2)
        sleep.assert_called_once_with(0.25)

    def test_uses_stale_cache_when_refresh_fails(self):
        path = f"/test/stale/{uuid4().hex}"
        payload = nearby_fixture()
        with (
            patch("app.services.fuel_api._api_headers", return_value={}),
            patch(
                "app.services.fuel_api._request_with_retries",
                side_effect=[payload, FuelAPIError("upstream unavailable")],
            ),
        ):
            cached = _cached_api_json("GET", path, ttl_seconds=300)
            stale = _cached_api_json(
                "GET",
                path,
                ttl_seconds=300,
                force_refresh=True,
            )

        self.assertFalse(cached[2])
        self.assertTrue(stale[2])
        self.assertEqual(stale[0], payload)
        self.assertIn("upstream unavailable", stale[3])


if __name__ == "__main__":
    unittest.main()
