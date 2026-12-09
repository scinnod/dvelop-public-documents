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

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_warns_about_trusted_proxy_with_published_port(self):
        with mock.patch.dict(os.environ, {"BIND_ADDRESS": "0.0.0.0"}):
            self.assertIn("publicdocs.W002", ids())
        with mock.patch.dict(os.environ, {"BIND_ADDRESS": "127.0.0.1"}):
            self.assertNotIn("publicdocs.W002", ids())
