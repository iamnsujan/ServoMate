import os
import unittest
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


if __name__ == "__main__":
    unittest.main()
