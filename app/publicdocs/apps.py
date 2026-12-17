import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from django.apps import AppConfig
from django.conf import settings
from django.core import checks

PLACEHOLDER_REPOSITORY_ID = "00000000-0000-0000-0000-000000000000"
_FORBIDDEN_ID_SAMPLES = ["..", ".", "a/b", "a%2f", "a?b", "a#b", "a b", "a\n", "a\\b"] + [
    prefix + "\u0660" * n for prefix in ("", "P", "PP") for n in range(1, 13)
]
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


@checks.register()
def configuration_checks(app_configs, **kwargs):
    errors = []
    if not (settings.DMS_API_KEY or (settings.DMS_USERNAME and settings.DMS_PASSWORD)):
        errors.append(
            checks.Error(
                "No DMS credentials configured.",
                hint="Set DMS_API_KEY (preferred) or DMS_USERNAME and DMS_PASSWORD.",
                id="publicdocs.E001",
            )
        )

    for name in ("DMS_BASE_URL", "REDIRECT_BASE_URL"):
        parts = urlsplit(getattr(settings, name))
        allowed_schemes = {"https", "http"} if settings.DEBUG else {"https"}
        if parts.scheme not in allowed_schemes or not parts.hostname or parts.query or parts.fragment:
            errors.append(
                checks.Error(
                    f"{name} must be an https URL without query or fragment.",
                    id="publicdocs.E002",
                )
            )

    redirect_host = urlsplit(settings.REDIRECT_BASE_URL).hostname or ""
    for allowed in settings.ALLOWED_HOSTS:
        if allowed.lstrip(".").lower() == redirect_host.lower():
            errors.append(
                checks.Error(
                    f"REDIRECT_BASE_URL host {redirect_host!r} is also served by this service (ALLOWED_HOSTS): "
                    "unhandled paths would redirect to themselves.",
                    id="publicdocs.E003",
                )
            )

    if not _UUID.fullmatch(settings.DMS_REPOSITORY_ID):
        errors.append(
            checks.Warning(
                "DMS_REPOSITORY_ID does not look like a UUID.",
                id="publicdocs.W001",
            )
        )
    if settings.DOCUMENT_ALLOWLIST_FILE and not Path(settings.DOCUMENT_ALLOWLIST_FILE).is_file():
        errors.append(
            checks.Error(
                "DOCUMENT_ALLOWLIST_FILE is set but the file does not exist; every request would be denied.",
                id="publicdocs.E004",
            )
        )
    if settings.STATUS_PASSWORD and len(settings.STATUS_PASSWORD) < 16:
        errors.append(
            checks.Error(
                "STATUS_PASSWORD must be at least 16 characters long.",
                hint='Generate one with: python3 -c "import secrets; print(secrets.token_urlsafe(24))"',
                id="publicdocs.E005",
            )
        )
    if settings.DMS_REPOSITORY_ID == PLACEHOLDER_REPOSITORY_ID:
        errors.append(
            checks.Error(
                "DMS_REPOSITORY_ID still has the placeholder value from .env.example.",
                id="publicdocs.E006",
            )
        )
    if "*" in settings.ALLOWED_HOSTS:
        errors.append(checks.Error("ALLOWED_HOSTS must not contain '*'.", id="publicdocs.E007"))
    if any(re.fullmatch(settings.DOCUMENT_ID_PATTERN, candidate) for candidate in _FORBIDDEN_ID_SAMPLES):
        errors.append(
            checks.Error(
                "DOCUMENT_ID_PATTERN is too permissive: it accepts dots, slashes, '%', '?', '#', spaces, "
                "line breaks, backslashes or non-ASCII digits.",
                hint="Use an explicit pattern such as [A-Z]{1,2}[0-9]{6,12} (write [0-9], not \\d).",
                id="publicdocs.E008",
            )
        )
    if re.fullmatch(settings.DOCUMENT_ID_PATTERN, ""):
        errors.append(
            checks.Error(
                "DOCUMENT_ID_PATTERN must not match an empty document id.",
                hint="Require at least one character, e.g. [A-Z]{1,2}[0-9]{6,12} (not [A-Z]*).",
                id="publicdocs.E009",
            )
        )
    if settings.LINK_TOOL_ACCESS == "internal" and not settings.LINK_ALLOWED_NETWORKS:
        errors.append(
            checks.Error(
                "LINK_TOOL_ACCESS=internal requires LINK_ALLOWED_IPS.",
                hint="Set LINK_ALLOWED_IPS (comma separated addresses or CIDR networks) or use "
                "LINK_TOOL_ACCESS=off/public instead.",
                id="publicdocs.E010",
            )
        )
    bind_address = os.environ.get("BIND_ADDRESS", "127.0.0.1")
    if settings.TRUSTED_PROXY_COUNT > 0 and bind_address not in {"127.0.0.1", "::1", "localhost"}:
        errors.append(
            checks.Warning(
                f"TRUSTED_PROXY_COUNT={settings.TRUSTED_PROXY_COUNT} but BIND_ADDRESS={bind_address} publishes the "
                "port beyond this host. If clients can reach it without a proxy, they can forge X-Forwarded-For "
                "and bypass the per-IP rate limit; set TRUSTED_PROXY_COUNT=0 in that case.",
                id="publicdocs.W002",
            )
        )
    return errors


class PublicDocsConfig(AppConfig):
    name = "publicdocs"
    default_auto_field = "django.db.models.BigAutoField"
