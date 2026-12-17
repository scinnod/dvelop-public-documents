import ipaddress
import os
from unittest import mock

from django.test import SimpleTestCase, override_settings

from publicdocs.apps import PLACEHOLDER_REPOSITORY_ID, configuration_checks


def ids():
    return {message.id for message in configuration_checks(None)}


class ConfigurationCheckTests(SimpleTestCase):
    def test_test_configuration_is_clean(self):
        self.assertEqual(ids(), set())

    @override_settings(STATUS_PASSWORD="short-password")
    def test_short_status_password_is_an_error(self):
        self.assertIn("publicdocs.E005", ids())

    @override_settings(DMS_REPOSITORY_ID=PLACEHOLDER_REPOSITORY_ID)
    def test_placeholder_repository_id_is_an_error(self):
        self.assertIn("publicdocs.E006", ids())

    @override_settings(ALLOWED_HOSTS=["*"])
    def test_wildcard_host_is_an_error(self):
        self.assertIn("publicdocs.E007", ids())

    def test_permissive_id_patterns_are_errors(self):
        for pattern in [r".*", r"[A-Z0-9./]+", r"[A-Z]{1,2}\d{6,12}", r"[^/]+"]:
            with override_settings(DOCUMENT_ID_PATTERN=pattern):
                self.assertIn("publicdocs.E008", ids(), pattern)
        with override_settings(DOCUMENT_ID_PATTERN=r"[A-Z]{1,2}[0-9]{6,12}"):
            self.assertNotIn("publicdocs.E008", ids())

    def test_pattern_matching_an_empty_id_is_an_error(self):
        with override_settings(DOCUMENT_ID_PATTERN=r"[A-Z]*"):
            self.assertIn("publicdocs.E009", ids())
        with override_settings(DOCUMENT_ID_PATTERN=r"[A-Z]+"):
            self.assertNotIn("publicdocs.E009", ids())

    def test_internal_link_tool_without_networks_is_an_error(self):
        with override_settings(LINK_TOOL_ACCESS="internal"):
            self.assertIn("publicdocs.E010", ids())
        with override_settings(
            LINK_TOOL_ACCESS="internal", LINK_ALLOWED_NETWORKS=[ipaddress.ip_network("203.0.113.0/24")]
        ):
            self.assertNotIn("publicdocs.E010", ids())

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_warns_about_trusted_proxy_with_published_port(self):
        with mock.patch.dict(os.environ, {"BIND_ADDRESS": "0.0.0.0"}):
            self.assertIn("publicdocs.W002", ids())
        with mock.patch.dict(os.environ, {"BIND_ADDRESS": "127.0.0.1"}):
            self.assertNotIn("publicdocs.W002", ids())


class BrandingLanguageTests(SimpleTestCase):
    def load(self, value):
        from config.envutil import env_language

        with mock.patch.dict(os.environ, {"BRANDING_LANGUAGE": value}):
            return env_language("BRANDING_LANGUAGE", "de")

    def test_valid_language_tags(self):
        for tag in ("de", "en", "en-GB", "zh-Hant-TW", "sr-Latn", "es-419", "fil"):
            self.assertEqual(self.load(tag), tag)

    def test_empty_uses_the_default(self):
        self.assertEqual(self.load(""), "de")

    def test_everything_else_stops_the_start(self):
        from django.core.exceptions import ImproperlyConfigured

        for bad in ('de"><script>', "d", "deutsch", "de_DE", "de-", "en-GB-x-priv", "de en", "en-12", "../x"):
            with self.assertRaises(ImproperlyConfigured, msg=bad):
                self.load(bad)


class StatusAllowedIpsSettingTests(SimpleTestCase):
    def load(self, value):
        import importlib

        from config import settings as settings_module

        with mock.patch.dict(os.environ, {"STATUS_ALLOWED_IPS": value}):
            return importlib.reload(settings_module).STATUS_ALLOWED_NETWORKS

    def tearDown(self):
        self.load("")

    def test_addresses_and_networks_are_parsed(self):
        networks = self.load("203.0.113.7, 10.0.0.0/8 ,2001:db8::/32")
        self.assertEqual([str(n) for n in networks], ["203.0.113.7/32", "10.0.0.0/8", "2001:db8::/32"])

    def test_empty_means_no_restriction(self):
        self.assertEqual(self.load(""), [])

    def test_invalid_entry_stops_the_start(self):
        from django.core.exceptions import ImproperlyConfigured

        for bad in ("not-an-ip", "10.0.0.0/33", "10.0.0.0/8;"):
            with self.assertRaises(ImproperlyConfigured, msg=bad):
                self.load(bad)
