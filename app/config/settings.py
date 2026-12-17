"""
Django settings for dvelop-public-documents.

All configuration comes from environment variables (see .env.example).
The application deliberately uses no sessions, no auth, no admin and no CSRF
machinery: it only serves GET requests and stores no user state.
"""

import ipaddress
import re
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.utils.csp import CSP

from .envutil import env_bool, env_choice, env_float, env_int, env_language, env_list, env_str

BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = env_bool("DEBUG", False)

# --------------------------------------------------------------------------
# Secret key: generated on first container start (entrypoint.sh) and stored
# in the "secrets" volume. It is only needed by Django internals (signing);
# no feature of this app depends on its value.
# --------------------------------------------------------------------------
_secret_file = env_str("SECRET_KEY_FILE")
if env_str("SECRET_KEY"):
    SECRET_KEY = env_str("SECRET_KEY")
elif _secret_file and Path(_secret_file).is_file():
    SECRET_KEY = Path(_secret_file).read_text(encoding="utf-8").strip()
elif DEBUG:
    SECRET_KEY = "insecure-development-key-do-not-use-in-production"  # noqa: S105
else:
    raise ImproperlyConfigured("No secret key: set SECRET_KEY or provide SECRET_KEY_FILE (created by entrypoint.sh).")

ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1" if DEBUG else "")
if not ALLOWED_HOSTS:
    raise ImproperlyConfigured("ALLOWED_HOSTS must list the public host name(s) of this service.")

# --------------------------------------------------------------------------
# Application definition
# --------------------------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.staticfiles",
    "django_ratelimit",
    "publicdocs",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "publicdocs.middleware.HostValidationMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "publicdocs.context_processors.branding",
            ],
        },
    },
]

# --------------------------------------------------------------------------
# Database (SQLite in a volume; WAL for concurrent readers/writer)
# --------------------------------------------------------------------------
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": env_str("DATABASE_PATH", str(BASE_DIR / "data" / "db.sqlite3")),
        "OPTIONS": {
            "timeout": 20,
            "transaction_mode": "IMMEDIATE",
            "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
        },
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --------------------------------------------------------------------------
# Localisation
# --------------------------------------------------------------------------
LANGUAGE_CODE = "en"
TIME_ZONE = env_str("TIME_ZONE", "Europe/Berlin")
USE_I18N = False
USE_TZ = True

# --------------------------------------------------------------------------
# Static files (Bootstrap is vendored; nothing is loaded from a CDN)
# --------------------------------------------------------------------------
STATIC_URL = "/public/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
WHITENOISE_KEEP_ONLY_HASHED_FILES = True

# --------------------------------------------------------------------------
# HTTP security headers
# --------------------------------------------------------------------------
SECURE_CSP = {
    "default-src": [CSP.NONE],
    "style-src": [CSP.SELF],
    "img-src": [CSP.SELF],
    "base-uri": [CSP.NONE],
    "form-action": [CSP.NONE],
    "frame-ancestors": [CSP.NONE],
}
X_FRAME_OPTIONS = "DENY"
SECURE_REFERRER_POLICY = "same-origin"
SECURE_HSTS_SECONDS = env_int("HSTS_SECONDS", 0, minimum=0)
SECURE_HSTS_INCLUDE_SUBDOMAINS = False

# --------------------------------------------------------------------------
# Logging (stdout only; never contains IPs or credentials)
# --------------------------------------------------------------------------
LOG_LEVEL = env_choice("LOG_LEVEL", "info", ("debug", "info", "warning", "error")).upper()
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": LOG_LEVEL},
    "loggers": {"django.server": {"level": "WARNING"}, "httpx": {"level": "WARNING"}},
}

# ==========================================================================
# Application settings
# ==========================================================================
SITE_NAME = env_str("SITE_NAME", "Public documents")
# Shown in the footer; defaults to the site name.
INSTITUTION_NAME = env_str("INSTITUTION_NAME", SITE_NAME)
# Language of the texts configured here (site name, institution, footer labels); used for the lang attribute only.
BRANDING_LANGUAGE = env_language("BRANDING_LANGUAGE", "de")
# "#" is optional: an unquoted "#" can be taken for a comment by some env file parsers.
PRIMARY_COLOR = "#" + env_str("PRIMARY_COLOR", "0d6efd").lstrip("#")
if not re.fullmatch(r"#[0-9a-fA-F]{6}", PRIMARY_COLOR):
    raise ImproperlyConfigured("PRIMARY_COLOR must be a 6 digit hex colour like e30613.")
LOGO_PATH = env_str("LOGO_PATH", "/branding/logo.png")
IMPRINT_URL = env_str("IMPRINT_URL")
IMPRINT_LABEL = env_str("IMPRINT_LABEL", "Impressum")
PRIVACY_URL = env_str("PRIVACY_URL")
PRIVACY_LABEL = env_str("PRIVACY_LABEL", "Datenschutz")
CONTACT_EMAIL = env_str("CONTACT_EMAIL")
# Link to the source code in the page footer (Apache-2.0 project); empty hides it, forks can point to their own.
SOURCE_URL = env_str("SOURCE_URL", "https://github.com/scinnod/dvelop-public-documents")

# --- d.velop DMS connection ------------------------------------------------
DMS_BASE_URL = env_str("DMS_BASE_URL", required=True).rstrip("/")
DMS_REPOSITORY_ID = env_str("DMS_REPOSITORY_ID", required=True)
DMS_API_KEY = env_str("DMS_API_KEY")
DMS_USERNAME = env_str("DMS_USERNAME")
DMS_PASSWORD = env_str("DMS_PASSWORD")
DMS_VERIFY_TLS = env_bool("DMS_VERIFY_TLS", True)
DMS_CA_BUNDLE = env_str("DMS_CA_BUNDLE")
DMS_CONNECT_TIMEOUT = env_float("DMS_CONNECT_TIMEOUT", 5.0, minimum=0.5)
DMS_READ_TIMEOUT = env_float("DMS_READ_TIMEOUT", 30.0, minimum=1.0)
# Order in which the document blobs are tried: "main" is the original file,
# "p1" the generated (dependent) PDF rendition.
DMS_BLOB_ORDER = env_list("DMS_BLOB_ORDER", "main,p1")
if not DMS_BLOB_ORDER or not set(DMS_BLOB_ORDER) <= {"main", "p1"}:
    raise ImproperlyConfigured("DMS_BLOB_ORDER must be a comma separated list of 'main' and/or 'p1'.")

# --- document delivery -------------------------------------------------------
DOCUMENT_ID_PATTERN = env_str("DOCUMENT_ID_PATTERN", r"[A-Z]{1,2}[0-9]{6,12}")
try:
    re.compile(DOCUMENT_ID_PATTERN)
except re.error as exc:
    raise ImproperlyConfigured(f"DOCUMENT_ID_PATTERN is not a valid regular expression: {exc}") from exc
DOCUMENT_ALLOWLIST_FILE = env_str("DOCUMENT_ALLOWLIST_FILE")
# Additionally accept the readable URL form /public/download/<document id> next to the legacy
# /public/download?Q4=<id>. Default false = status quo: only the legacy URL, other paths are
# redirected to the DMS web client as before.
READABLE_DOWNLOAD_URLS = env_bool("READABLE_DOWNLOAD_URLS", False)
ALLOWED_CONTENT_TYPES = [t.lower() for t in env_list("ALLOWED_CONTENT_TYPES", "application/pdf")]
CONTENT_DISPOSITION = env_choice("CONTENT_DISPOSITION", "attachment", ("attachment", "inline"))
CACHE_MAX_AGE = env_int("CACHE_MAX_AGE", 60, minimum=0)

# --- other paths -------------------------------------------------------------
REDIRECT_BASE_URL = env_str("REDIRECT_BASE_URL", DMS_BASE_URL).rstrip("/")
REDIRECT_PERMANENT = env_bool("REDIRECT_PERMANENT", False)

# --- proxy awareness and rate limiting ---------------------------------------
# Fail-safe default: trust no X-Forwarded-* header. Set to the number of reverse proxies in front.
TRUSTED_PROXY_COUNT = env_int("TRUSTED_PROXY_COUNT", 0, minimum=0, maximum=10)
RATE_LIMIT_PER_IP = env_str("RATE_LIMIT_PER_IP", "60/m")
RATE_LIMIT_GLOBAL = env_str("RATE_LIMIT_GLOBAL", "600/m")
for _name, _rate in (("RATE_LIMIT_PER_IP", RATE_LIMIT_PER_IP), ("RATE_LIMIT_GLOBAL", RATE_LIMIT_GLOBAL)):
    if not re.fullmatch(r"[0-9]+/[0-9]*[smhd]", _rate):
        raise ImproperlyConfigured(f"{_name} must look like '60/m' (s, m, h or d), got {_rate!r}.")

RATELIMIT_IP_META_KEY = "publicdocs.netutils.client_ip"
RATELIMIT_IPV4_MASK = 32
RATELIMIT_IPV6_MASK = 56  # a customer usually gets at least a /56; /64 buckets would be trivial to multiply
# Gunicorn runs one worker process with several threads, so the process-local
# cache is the shared state; django-ratelimit's "not a shared cache" check
# does not apply to this deployment model.
SILENCED_SYSTEM_CHECKS = ["django_ratelimit.E003", "django_ratelimit.W001"]
# MAX_ENTRIES is raised so that many distinct client addresses cannot evict rate-limit counters.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "OPTIONS": {"MAX_ENTRIES": 200_000, "CULL_FREQUENCY": 10},
    }
}

# --- concurrency (gunicorn runs 16 threads; some must stay free for other pages) ---
MAX_CONCURRENT_DOWNLOADS = env_int("MAX_CONCURRENT_DOWNLOADS", 12, minimum=1)
MAX_CONCURRENT_PER_IP = env_int("MAX_CONCURRENT_PER_IP", 3, minimum=1)
DOWNLOAD_MAX_SECONDS = env_int("DOWNLOAD_MAX_SECONDS", 300, minimum=10)

# --- statistics log ----------------------------------------------------------
LOG_RETENTION_DAYS = env_int("LOG_RETENTION_DAYS", 365, minimum=1)
# Rolling limit: when exceeded, the oldest rows (failed requests first) are deleted.
LOG_MAX_ROWS = env_int("LOG_MAX_ROWS", 200_000, minimum=1000)
LOG_IP_ENABLED = env_bool("LOG_IP_ENABLED", False)
LOG_IPV4_PREFIX = env_int("LOG_IPV4_PREFIX", 24, minimum=0, maximum=32)
LOG_IPV6_PREFIX = env_int("LOG_IPV6_PREFIX", 48, minimum=0, maximum=128)
LOG_REFERRER = env_choice("LOG_REFERRER", "full", ("none", "origin", "path", "full"))

# --- link tool (/public/link) ------------------------------------------------
# off = tool disabled (404, the fail-safe default); internal = only clients in LINK_ALLOWED_IPS may
# use it; public = everyone. Whatever the mode, the availability check runs through the same
# protections as a download (same rate-limit groups, allow-list, concurrency gate).
LINK_TOOL_ACCESS = env_choice("LINK_TOOL_ACCESS", "off", ("off", "internal", "public"))
try:
    LINK_ALLOWED_NETWORKS = [ipaddress.ip_network(item, strict=False) for item in env_list("LINK_ALLOWED_IPS")]
except ValueError as exc:
    raise ImproperlyConfigured(
        f"LINK_ALLOWED_IPS must be a comma separated list of IP addresses or CIDR networks: {exc}"
    ) from exc

# --- status page ---------------------------------------------------------------
# Empty password = status page disabled. Any user name is accepted.
STATUS_PASSWORD = env_str("STATUS_PASSWORD")
# By default the status page is only served over HTTPS (as reported by the trusted proxy).
STATUS_ALLOW_HTTP = env_bool("STATUS_ALLOW_HTTP", False)
# Optional: only these client addresses/networks may reach the status page; others get the same 404 as when it is
# disabled. Empty = no restriction.
try:
    STATUS_ALLOWED_NETWORKS = [ipaddress.ip_network(item, strict=False) for item in env_list("STATUS_ALLOWED_IPS")]
except ValueError as exc:
    raise ImproperlyConfigured(
        f"STATUS_ALLOWED_IPS must be a comma separated list of IP addresses or CIDR networks: {exc}"
    ) from exc
STATUS_WINDOW_DAYS = env_int("STATUS_WINDOW_DAYS", 30, minimum=1)
