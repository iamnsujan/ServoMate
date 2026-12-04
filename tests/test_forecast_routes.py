import unittest
from datetime import date, timedelta
from unittest.mock import patch

from fastapi import HTTPException

from app.main import get_fuel_forecast
from app.services.supabase_service import SupabaseError


class ForecastRouteTests(unittest.IsolatedAsyncioTestCase):
    @patch("app.main.get_daily_price_averages", return_value=[])
    async def test_returns_honest_no_data_state(self, get_averages):
        response = await get_fuel_forecast("U91", "sydney_metro", 90)

        self.assertEqual(response["status"], "no_data")
        self.assertEqual(response["forecast"], [])
        self.assertTrue(response["estimate"])
        get_averages.assert_called_once_with("U91", "sydney_metro", 90)

    @patch("app.main.get_daily_price_averages")
    async def test_returns_regional_seven_day_estimate(self, get_averages):
        start = date(2026, 11, 1)
        get_averages.return_value = [
            (start + timedelta(days=index), 180.0 + (index % 7))
            for index in range(35)
        ]

        response = await get_fuel_forecast("U91", "newcastle_hunter", 90)

        self.assertEqual(response["region"], "newcastle_hunter")
        self.assertEqual(len(response["forecast"]), 7)
        self.assertTrue(response["estimate"])
        self.assertTrue(all("lower80" in point and "upper80" in point for point in response["forecast"]))

    @patch(
        "app.main.get_daily_price_averages",
        side_effect=SupabaseError("Supabase is unavailable."),
    )
    async def test_reports_database_history_failure(self, _get_averages):
        with self.assertRaises(HTTPException) as raised:
            await get_fuel_forecast("U91", "sydney_metro", 90)

        self.assertEqual(raised.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
