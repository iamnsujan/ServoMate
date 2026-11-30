import unittest

import pandas as pd

from app.services.map_generator import generate_cheapest_stations_map


class MapGeneratorTests(unittest.TestCase):
    def test_map_uses_openstreetmap_tiles_without_a_carto_api_key(self):
        map_html = generate_cheapest_stations_map(pd.DataFrame())

        self.assertIn("tile.openstreetmap.org", map_html)
        self.assertNotIn("cartocdn.com", map_html)


if __name__ == "__main__":
    unittest.main()
