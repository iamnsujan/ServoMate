import unittest
from datetime import date

import pandas as pd

from app.services.analytics import build_weekly_forecast


class WeeklyForecastTests(unittest.TestCase):
    def test_builds_daily_actuals_and_projects_remaining_week_trend(self):
        prices = pd.DataFrame(
            [
                {"fueltype": "U91", "price": 180, "lastupdated": "2026-12-01T10:00:00"},
                {"fueltype": "U91", "price": 182, "lastupdated": "2026-12-02T10:00:00"},
                {"fueltype": "U91", "price": 190, "lastupdated": None},
                {"fueltype": "P95", "price": 200, "lastupdated": "2026-12-02T10:00:00"},
            ]
        )

        forecast = build_weekly_forecast(prices, "U91", today=date(2026, 12, 2))

        self.assertEqual(forecast["actual"][1:3], [180.0, 182.0])
        self.assertEqual(forecast["forecast"][2:5], [182.0, 184.0, 186.0])
        self.assertIsNone(forecast["forecast"][0])

    def test_uses_current_average_when_this_week_has_no_timestamped_actuals(self):
        prices = pd.DataFrame(
            [{"fueltype": "U91", "price": 185.5, "lastupdated": "2023-11-01T10:00:00"}]
        )

        forecast = build_weekly_forecast(prices, "U91", today=date(2026, 12, 2))

        self.assertTrue(forecast["has_data"])
        self.assertFalse(forecast["has_actuals"])
        self.assertEqual(forecast["forecast"][2:], [185.5] * 5)
        self.assertEqual(forecast["actual"], [None] * 7)


if __name__ == "__main__":
    unittest.main()
