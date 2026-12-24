import os
from unittest import TestCase
from unittest.mock import patch

from app.main import cors_origins


class WebOrigin(TestCase):
    def test_explicit_allowlist_is_respected(self):
        with patch.dict(os.environ, CORS_ORIGINS="https://a.example, https://b.example/"):
            self.assertEqual(cors_origins(), ["https://a.example", "https://b.example"])

    def test_chatgpt_site_is_allowed_by_default(self):
        site = "https://entrelineas-lectura-gera.urbanjay7.chatgpt.site"
        self.assertIn(site, cors_origins())
        self.assertNotIn(site + ".example.org", cors_origins())
