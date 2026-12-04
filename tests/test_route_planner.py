import unittest
from unittest.mock import Mock, patch

import pandas as pd

from app.services.route_planner import _geocode, plan_refuel, search_locations
from app.services.vehicle_data import _match_efficiency


class RoutePlannerTests(unittest.TestCase):
    @patch("app.services.route_planner._geocode", side_effect=[(0.0, 0.0), (0.0, 1.0)])
    @patch("app.services.route_planner.requests.get")
    def test_selects_cheapest_station_within_range_and_reserve(self, get, _geocode):
        response = Mock()
        response.ok = True
        response.json.return_value = {
            "code": "Ok",
            "routes": [
                {
                    "geometry": {"coordinates": [[0.0, 0.0], [1.0, 0.0]]},
                    "distance": 111000,
                    "duration": 6000,
                }
            ],
        }
        get.return_value = response
        stations = pd.DataFrame(
            [
                {
                    "stationname": "Reachable cheap station",
                    "fueltype": "P95",
                    "price": 180.0,
                    "lat": 0.0,
                    "lng": 0.5,
                },
                {
                    "stationname": "Reachable expensive station",
                    "fueltype": "P95",
                    "price": 195.0,
                    "lat": 0.0,
                    "lng": 0.1,
                },
                {
                    "stationname": "Cheapest but out of range",
                    "fueltype": "P95",
                    "price": 150.0,
                    "lat": 0.0,
                    "lng": 0.9,
                },
            ]
        )

        result = plan_refuel("Sydney", "Canberra", 10, 50, 10, "P95", stations)

        self.assertEqual(result["reachable_km"], 85.0)
        self.assertEqual(result["reserve_percent"], 15)
        self.assertEqual(result["recommendation"]["name"], "Reachable cheap station")
        self.assertEqual(len(result["alternatives"]), 2)


class LocationSearchTests(unittest.TestCase):
    @patch("app.services.route_planner.requests.get")
    def test_suggests_only_australian_locations(self, get):
        response = Mock()
        response.ok = True
        response.json.return_value = {
            "features": [
                {
                    "properties": {
                        "name": "Canberra",
                        "state": "Australian Capital Territory",
                        "postcode": "2600",
                        "countrycode": "AU",
                    },
                    "geometry": {"coordinates": [149.1, -35.3]},
                },
                {
                    "properties": {"name": "Canberra", "countrycode": "US"},
                    "geometry": {"coordinates": [-122.3, 47.6]},
                },
            ]
        }
        get.return_value = response

        locations = search_locations("Canberra")

        self.assertEqual(
            locations,
            ["Canberra, Australian Capital Territory, 2600, Australia"],
        )
        self.assertEqual(get.call_args.kwargs["params"]["countrycode"], "AU")

    @patch("app.services.route_planner.requests.get")
    def test_geocodes_with_photon_australian_coordinates(self, get):
        response = Mock()
        response.ok = True
        response.json.return_value = {
            "features": [
                {
                    "properties": {"countrycode": "AU"},
                    "geometry": {"coordinates": [149.1, -35.3]},
                }
            ]
        }
        get.return_value = response

        self.assertEqual(_geocode("Canberra, Australian Capital Territory"), (-35.3, 149.1))
        self.assertEqual(get.call_args.kwargs["params"]["countrycode"], "AU")


class VehicleDataTests(unittest.TestCase):
    def test_reads_matching_model_year_consumption_from_guide_response(self):
        data = """<Vehicles>
          <Vehicle><Make>Example Motors</Make><Model>Roadster</Model><Year>2022</Year>
            <CombinedFuelConsumption>7.4 L/100km</CombinedFuelConsumption></Vehicle>
          <Vehicle><Make>Example Motors</Make><Model>Roadster</Model><Year>2021</Year>
            <CombinedFuelConsumption>8.1 L/100km</CombinedFuelConsumption></Vehicle>
        </Vehicles>"""

        self.assertEqual(_match_efficiency(data, "Example Motors", "Roadster", 2022), 7.4)


if __name__ == "__main__":
    unittest.main()
