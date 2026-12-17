"""Settings for the test suite: isolated from any developer or production environment."""

import os
import tempfile

_MANAGED = [
    "DEBUG",
    "TIME_ZONE",
    "HSTS_SECONDS",
    "LOG_LEVEL",
    "SITE_NAME",
    "INSTITUTION_NAME",
    "BRANDING_LANGUAGE",
    "PRIMARY_COLOR",
    "LOGO_PATH",
    "IMPRINT_URL",
    "IMPRINT_LABEL",
    "PRIVACY_URL",
    "PRIVACY_LABEL",
    "CONTACT_EMAIL",
    "SOURCE_URL",
    "DMS_USERNAME",
    "DMS_PASSWORD",
    "DMS_VERIFY_TLS",
    "DMS_CA_BUNDLE",
    "DMS_CONNECT_TIMEOUT",
    "DMS_READ_TIMEOUT",
    "DMS_BLOB_ORDER",
    "DOCUMENT_ID_PATTERN",
    "DOCUMENT_ALLOWLIST_FILE",
    "READABLE_DOWNLOAD_URLS",
    "ALLOWED_CONTENT_TYPES",
    "CONTENT_DISPOSITION",
    "CACHE_MAX_AGE",
    "REDIRECT_PERMANENT",
    "TRUSTED_PROXY_COUNT",
    "RATE_LIMIT_PER_IP",
    "RATE_LIMIT_GLOBAL",
    "LOG_RETENTION_DAYS",
    "LOG_IP_ENABLED",
    "LOG_IPV4_PREFIX",
    "LOG_IPV6_PREFIX",
    "LOG_REFERRER",
    "STATUS_PASSWORD",
    "STATUS_ALLOW_HTTP",
    "STATUS_ALLOWED_IPS",
    "LINK_TOOL_ACCESS",
    "LINK_ALLOWED_IPS",
    "LOG_MAX_ROWS",
    "MAX_CONCURRENT_DOWNLOADS",
    "MAX_CONCURRENT_PER_IP",
    "DOWNLOAD_MAX_SECONDS",
    "BIND_ADDRESS",
    "STATUS_WINDOW_DAYS",
    "SECRET_KEY_FILE",
    "DATABASE_PATH",
]
for _name in _MANAGED:
    os.environ.pop(_name, None)

os.environ.update(
    SECRET_KEY="test-secret-key",
    ALLOWED_HOSTS="testserver,d3web.example.org",
    DMS_BASE_URL="https://dms.example.org",
    DMS_REPOSITORY_ID="123e4567-e89b-12d3-a456-426614174000",
    DMS_API_KEY="test-api-key",
    REDIRECT_BASE_URL="https://dms.example.org",
)

from .settings import *  # noqa: E402, F403

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
STATIC_ROOT = tempfile.mkdtemp(prefix="publicdocs-test-static-")
LOGGING = {
    "version": 1,
    "disable_existing_loggers": True,
    "handlers": {"null": {"class": "logging.NullHandler"}},
    "root": {"handlers": ["null"]},
}
