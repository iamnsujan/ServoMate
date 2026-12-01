import unittest

import pandas as pd

from app.services.map_generator import generate_cheapest_stations_map


class MapGeneratorTests(unittest.TestCase):
    def test_map_uses_openstreetmap_tiles_without_a_carto_api_key(self):
        map_html = generate_cheapest_stations_map(pd.DataFrame())

        self.assertIn("tile.openstreetmap.org", map_html)
        self.assertNotIn("cartocdn.com", map_html)

    def test_map_includes_ten_cheapest_and_ten_nearest_stations(self):
        stations = pd.DataFrame(
            [
                {
                    "stationcode": str(index),
                    "stationname": f"Station {index}",
                    "fueltype": "U91",
                    "price": 120 + index,
                    "distance_km": 25 - index,
                    "lat": -33.8 - index / 1000,
                    "lng": 151.2,
                }
                for index in range(25)
            ]
        )

        map_html = generate_cheapest_stations_map(
            stations, user_lat=-33.8, user_lng=151.2
        )

        self.assertIn("Station 0", map_html)
        self.assertIn("Station 9", map_html)
        self.assertIn("Station 15", map_html)
        self.assertIn("Station 24", map_html)
        self.assertNotIn("Station 10", map_html)
        self.assertIn("Top nearest", map_html)


if __name__ == "__main__":
    unittest.main()
