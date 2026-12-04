import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from app.main import fuel_prices_for_location
from app.services.fuel_api import FuelDataSnapshot, Price, Station
from app.services.route_planner import RoutePlanningError


SYDNEY = ZoneInfo("Australia/Sydney")


def empty_snapshot():
    from datetime import datetime

    return FuelDataSnapshot((), (), datetime.now(SYDNEY))


def nearby_snapshot():
    from datetime import datetime

    station = Station(
        id="301",
        name="Fixture Station",
        brand="Example",
        address="10 Example Road",
        suburb=None,
        postcode=None,
        lat=-33.8,
        lng=151.2,
    )
    price = Price(
        station_id="301",
        fuel_type="U91",
        cents=180.5,
        updated_at=datetime(2026, 12, 4, 10, 15, tzinfo=SYDNEY),
    )
    return FuelDataSnapshot((station,), (price,), datetime.now(SYDNEY))


class FuelLocationRouteTests(unittest.IsolatedAsyncioTestCase):
    @patch("app.main.fetch_nearby_prices", return_value=nearby_snapshot())
    @patch("app.main.geocode_location", return_value=(-33.8, 151.2))
    @patch("app.main.fetch_prices_for_location", return_value=empty_snapshot())
    async def test_falls_back_to_labelled_nearby_results_when_location_endpoint_is_empty(
        self,
        location_request,
        geocode,
        nearby_request,
    ):
        result = await fuel_prices_for_location("U91", "2000", "Price", 10)

        self.assertTrue(result["locationFallback"])
        self.assertIn("within 10 km", result["notice"])
        self.assertEqual(result["prices"][0]["stationId"], "301")
        location_request.assert_called_once_with("U91", "2000", "Price")
        geocode.assert_called_once_with("2000")
        nearby_request.assert_called_once_with("U91", -33.8, 151.2, 10, "Price")

    @patch(
        "app.main.geocode_location",
        side_effect=RoutePlanningError("Could not match this location."),
    )
    @patch("app.main.fetch_prices_for_location", return_value=empty_snapshot())
    async def test_reports_unmatched_location_instead_of_returning_silent_empty_data(
        self,
        _location_request,
        _geocode,
    ):
        with self.assertRaises(HTTPException) as raised:
            await fuel_prices_for_location("U91", "not a place", "Price", 10)

        self.assertEqual(raised.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
