"""Unit tests for tests/scripts/smoke_tests_website.py."""

import unittest
from unittest.mock import MagicMock, patch
import requests

from tests.scripts import smoke_tests_website as smoke_website


class TestSmokeTestsWebsiteDiscovery(unittest.TestCase):
    """Verify dynamic route discovery against committed application.yaml and source/ files."""

    def test_get_available_languages_discovers_yaml_files_and_excludes_drafts(self) -> None:
        webapp_22_langs = smoke_website.get_available_languages("webapp", "2.2", ["hu"])
        self.assertIn("en", webapp_22_langs)
        self.assertIn("no_nb", webapp_22_langs)
        self.assertIn("pt_br", webapp_22_langs)
        self.assertNotIn("hu", webapp_22_langs)
        self.assertEqual(webapp_22_langs, sorted(webapp_22_langs))

    def test_build_test_routes_discovers_all_published_non_external_routes(self) -> None:
        routes = smoke_website.build_test_routes()
        self.assertGreater(len(routes), 0)

        editions = {edition for edition, _version, _lang, _url in routes}
        self.assertEqual(editions, {"webapp", "mobileapp", "companion", "eop"})
        self.assertNotIn("dbd", editions)

        urls_by_key = {(edition, version, lang): url for edition, version, lang, url in routes}
        self.assertNotIn(("webapp", "2.2", "hu"), urls_by_key)
        self.assertTrue(urls_by_key[("webapp", "2.2", "en")].endswith("/edition/webapp/VE2/2.2"))
        self.assertTrue(urls_by_key[("webapp", "3.0", "en")].endswith("/edition/webapp/VE2/3.0/en"))
        self.assertTrue(urls_by_key[("mobileapp", "2.0", "fa")].endswith("/edition/mobileapp/PC2/2.0/fa"))

    def test_build_api_routes_includes_non_external_edition_versions(self) -> None:
        api_routes = smoke_website.build_api_routes()
        pairs = {(edition, version) for edition, version, _url in api_routes}
        self.assertIn(("webapp", "2.2"), pairs)
        self.assertIn(("webapp", "3.0"), pairs)
        self.assertIn(("mobileapp", "1.1"), pairs)
        self.assertIn(("mobileapp", "2.0"), pairs)
        self.assertIn(("companion", "1.0"), pairs)
        self.assertIn(("eop", "5.0"), pairs)
        self.assertTrue(all(edition != "dbd" for edition, _version in pairs))


class TestCornucopiaWebsiteSmokeTests(unittest.TestCase):
    """Verify HTTP status and error handling in CornucopiaWebsiteSmokeTests."""

    def setUp(self) -> None:
        self.case = smoke_website.CornucopiaWebsiteSmokeTests("test_edition_translation_routes")

    def test_edition_translation_routes_passes_on_200(self) -> None:
        ok_response = MagicMock(status_code=200)
        with patch.object(smoke_website.requests, "get", return_value=ok_response) as mock_get:
            self.case.test_edition_translation_routes()
            self.assertGreater(mock_get.call_count, 0)

    def test_edition_translation_routes_fails_on_404_or_500(self) -> None:
        for status_code in (404, 500):
            with self.subTest(status_code=status_code):
                bad_response = MagicMock(status_code=status_code)
                with patch.object(smoke_website.requests, "get", return_value=bad_response):
                    with self.assertRaises(AssertionError) as ctx:
                        self.case.test_edition_translation_routes()
                    self.assertIn(f"{status_code} ", str(ctx.exception))

    def test_api_lang_routes_passes_on_200_and_fails_on_404_or_500(self) -> None:
        api_case = smoke_website.CornucopiaWebsiteSmokeTests("test_api_lang_routes")
        with patch.object(smoke_website.requests, "get", return_value=MagicMock(status_code=200)):
            api_case.test_api_lang_routes()

        for status_code in (404, 500):
            with self.subTest(status_code=status_code):
                with patch.object(smoke_website.requests, "get", return_value=MagicMock(status_code=status_code)):
                    with self.assertRaises(AssertionError) as ctx:
                        api_case.test_api_lang_routes()
                    self.assertIn(f"{status_code} ", str(ctx.exception))

    def test_get_handles_connection_error_and_timeout(self) -> None:
        with patch.object(smoke_website.requests, "get", side_effect=requests.exceptions.ConnectionError()):
            with self.assertRaises(AssertionError) as ctx:
                self.case._get("http://127.0.0.1:9/test")
            self.assertIn("Failed to connect", str(ctx.exception))

        with patch.object(smoke_website.requests, "get", side_effect=requests.exceptions.Timeout()):
            with self.assertRaises(AssertionError) as ctx:
                self.case._get("http://127.0.0.1:9/test")
            self.assertIn("Request timed out", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
