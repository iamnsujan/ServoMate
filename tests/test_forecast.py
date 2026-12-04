import unittest
from datetime import date, timedelta

from app.services.forecast import detect_cycle_length, forecast_prices


def weekly_prices(count: int = 42) -> list[tuple[date, float]]:
    start = date(2025, 1, 1)
    cycle = (12.0, 10.0, 8.0, 6.0, 4.0, 2.0, 0.0)
    return [
        (start + timedelta(days=index), 175.0 + index * 0.03 + cycle[index % 7])
        for index in range(count)
    ]


class ForecastTests(unittest.TestCase):
    def test_detects_cycle_from_history(self) -> None:
        self.assertEqual(detect_cycle_length(weekly_prices()), 7)

    def test_detects_multiday_cycle_without_assuming_a_week(self) -> None:
        start = date(2025, 1, 1)
        cycle = (0.0, 3.0, 6.0, 3.0, 0.0)
        observations = [
            (start + timedelta(days=index), 180.0 + index * 0.02 + cycle[index % 5])
            for index in range(40)
        ]

        self.assertEqual(detect_cycle_length(observations), 5)

    def test_returns_seven_forecasts_with_80_percent_bands_and_backtest(self) -> None:
        result = forecast_prices(weekly_prices())

        self.assertEqual(result["status"], "ready")
        self.assertFalse(result["limited_data"])
        self.assertEqual(len(result["forecast"]), 7)
        self.assertEqual(result["backtest"]["mape"] is not None, True)
        for point in result["forecast"]:
            self.assertLessEqual(point["lower80"], point["cents"])
            self.assertGreaterEqual(point["upper80"], point["cents"])

    def test_missing_days_and_duplicate_daily_observations_are_handled(self) -> None:
        observations = weekly_prices()
        observations = [item for index, item in enumerate(observations) if index not in {8, 17}]
        duplicate_day, duplicate_price = observations[0]
        observations.append((duplicate_day, duplicate_price + 2.0))

        result = forecast_prices(observations)

        self.assertEqual(len(result["forecast"]), 7)
        self.assertEqual(result["cycle_length_days"], 7)

    def test_outlier_does_not_dominate_the_trend_forecast(self) -> None:
        observations = weekly_prices(35)
        spike_day, _ = observations[24]
        observations[24] = (spike_day, 360.0)

        result = forecast_prices(observations)

        self.assertTrue(all(point["cents"] < 250 for point in result["forecast"]))

    def test_uses_trend_only_when_rolling_backtest_beats_seasonal_baseline(self) -> None:
        start = date(2025, 1, 1)
        rising_prices = [
            (start + timedelta(days=index), 150.0 + index * 0.5)
            for index in range(35)
        ]

        result = forecast_prices(rising_prices)

        self.assertEqual(result["model"], "seasonal_naive_plus_ew_trend")
        self.assertEqual(result["backtest"]["mae"], 0.0)

    def test_short_history_is_labelled_and_no_data_never_invents_a_forecast(self) -> None:
        short_history = [
            (date(2025, 1, 1) + timedelta(days=index), 170.0 + index)
            for index in range(8)
        ]
        limited = forecast_prices(short_history)
        empty = forecast_prices([])

        self.assertEqual(limited["status"], "limited_data")
        self.assertEqual(len(limited["forecast"]), 7)
        self.assertEqual(empty["status"], "no_data")
        self.assertEqual(empty["forecast"], [])
        self.assertIsNone(empty["expected_savings_cents"])

    def test_rejects_invalid_price_observations(self) -> None:
        with self.assertRaises(ValueError):
            forecast_prices([(date(2025, 1, 1), 0.0)])


if __name__ == "__main__":
    unittest.main()
