import os
import unittest
from datetime import date
from importlib import reload
from unittest.mock import patch

from app.services import supabase_service


class SupabaseServiceTests(unittest.TestCase):
    def test_uses_publishable_key_when_anon_key_is_not_set(self):
        try:
            with patch.dict(
                os.environ,
                {
                    "SUPABASE_URL": "https://example.supabase.co",
                    "SUPABASE_ANON_KEY": "",
                    "SUPABASE_PUBLISHABLE_KEY": "test-publishable-key",
                },
            ):
                reload(supabase_service)
                self.assertEqual(
                    supabase_service._auth_headers()["apikey"],
                    "test-publishable-key",
                )
        finally:
            reload(supabase_service)

    @patch("app.services.supabase_service.requests.post")
    def test_saves_station_and_price_rows_with_service_role_upserts(self, post):
        response = unittest.mock.Mock()
        response.ok = True
        response.json.return_value = []
        post.return_value = response
        with (
            patch.object(supabase_service, "SUPABASE_URL", "https://example.supabase.co"),
            patch.object(supabase_service, "SUPABASE_SERVICE_ROLE_KEY", "server-only-test-key"),
        ):
            result = supabase_service.save_fuel_snapshot(
                [{"id": "301", "name": "Fixture", "lat": -33.8, "lng": 151.2}],
                [
                    {
                        "station_id": "301",
                        "fuel_type": "U91",
                        "price": 180.5,
                        "observed_at": "2026-12-04T10:15:00+11:00",
                    }
                ],
            )

        self.assertEqual(result, (1, 1))
        self.assertEqual(
            [call.args[0].rsplit("/", 1)[-1] for call in post.call_args_list],
            ["stations", "price_snapshots"],
        )
        self.assertEqual(
            post.call_args_list[1].kwargs["params"]["on_conflict"],
            "station_id,fuel_type,observed_at",
        )

    def test_snapshot_persistence_requires_service_role_key(self):
        with (
            patch.object(supabase_service, "SUPABASE_URL", "https://example.supabase.co"),
            patch.object(supabase_service, "SUPABASE_SERVICE_ROLE_KEY", ""),
            self.assertRaisesRegex(supabase_service.SupabaseError, "SERVICE_ROLE_KEY"),
        ):
            supabase_service.save_fuel_snapshot(
                [{"id": "301"}],
                [{"station_id": "301", "fuel_type": "U91"}],
            )

    @patch("app.services.supabase_service.requests.post")
    def test_loads_valid_daily_price_averages_through_public_rpc(self, post):
        response = unittest.mock.Mock()
        response.ok = True
        response.json.return_value = [
            {"observed_day": "2026-12-04", "average_cents": 180.5, "station_count": 12}
        ]
        post.return_value = response
        with (
            patch.object(supabase_service, "SUPABASE_URL", "https://example.supabase.co"),
            patch.object(supabase_service, "SUPABASE_ANON_KEY", "public-test-key"),
        ):
            averages = supabase_service.get_daily_price_averages(
                "U91",
                "sydney_metro",
                90,
            )

        self.assertEqual(averages, [(date(2026, 12, 4), 180.5)])
        self.assertTrue(post.call_args.args[0].endswith("/rpc/get_daily_fuel_averages"))
        self.assertEqual(post.call_args.kwargs["json"]["p_region"], "sydney_metro")

    @patch("app.services.supabase_service.requests.post")
    def test_rejects_malformed_daily_price_averages(self, post):
        response = unittest.mock.Mock()
        response.ok = True
        response.json.return_value = [
            {"observed_day": "not-a-date", "average_cents": 180.5}
        ]
        post.return_value = response
        with (
            patch.object(supabase_service, "SUPABASE_URL", "https://example.supabase.co"),
            patch.object(supabase_service, "SUPABASE_ANON_KEY", "public-test-key"),
            self.assertRaisesRegex(supabase_service.SupabaseError, "invalid regional"),
        ):
            supabase_service.get_daily_price_averages("U91", "sydney_metro", 90)


if __name__ == "__main__":
    unittest.main()
