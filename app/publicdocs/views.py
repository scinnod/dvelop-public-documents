import base64
import binascii
import hmac
import ipaddress
import logging
import re
import threading
from pathlib import Path
from urllib.parse import quote

from django.conf import settings
from django.db import DatabaseError, connection
from django.http import (
    FileResponse,
    HttpResponse,
    HttpResponsePermanentRedirect,
    HttpResponseRedirect,
    JsonResponse,
    StreamingHttpResponse,
)
from django.shortcuts import render
from django.utils.csp import CSP
from django.utils.http import content_disposition_header
from django.views.decorators.csp import csp_override
from django_ratelimit import ALL
from django_ratelimit.core import is_ratelimited

from . import dms, logbook, theme
from .downloads import GuardedStream, gate
from .models import DownloadLog
from .netutils import client_ip, is_https

logger = logging.getLogger(__name__)

ERROR_TEXTS = {
    400: (
        "Ungültige Anfrage",
        "Invalid request",
        "Der Link ist unvollständig oder fehlerhaft.",
        "The link is incomplete or malformed.",
    ),
    401: (
        "Anmeldung erforderlich",
        "Authentication required",
        "Für diese Seite ist eine Anmeldung erforderlich.",
        "This page requires authentication.",
    ),
    403: (
        "HTTPS erforderlich",
        "HTTPS required",
        "Diese Seite ist nur über eine verschlüsselte Verbindung (HTTPS) erreichbar.",
        "This page is only available over an encrypted connection (HTTPS).",
    ),
    404: (
        "Dokument nicht verfügbar",
        "Document not available",
        "Das angeforderte Dokument existiert nicht oder ist nicht öffentlich zugänglich.",
        "The requested document does not exist or is not publicly available.",
    ),
    405: (
        "Methode nicht erlaubt",
        "Method not allowed",
        "Diese Anfrage-Methode wird nicht unterstützt.",
        "This request method is not supported.",
    ),
    429: (
        "Zu viele Anfragen",
        "Too many requests",
        "Bitte warten Sie einen Moment und versuchen Sie es dann erneut.",
        "Please wait a moment and try again.",
    ),
    500: (
        "Interner Fehler",
        "Internal error",
        "Es ist ein unerwarteter Fehler aufgetreten.",
        "An unexpected error occurred.",
    ),
    503: (
        "Dokumentenserver vorübergehend nicht erreichbar",
        "Document server temporarily unavailable",
        "Das Dokument kann derzeit nicht abgerufen werden. Bitte versuchen Sie es später erneut.",
        "The document cannot be retrieved right now. Please try again later.",
    ),
}


def error_page(request, status: int, headers: dict | None = None) -> HttpResponse:
    title_de, title_en, text_de, text_en = ERROR_TEXTS[status]
    response = render(
        request,
        "publicdocs/error.html",
        {"code": status, "title_de": title_de, "title_en": title_en, "text_de": text_de, "text_en": text_en},
        status=status,
    )
    response["Cache-Control"] = "no-store"
    for name, value in (headers or {}).items():
        response[name] = value
    return response


def bad_request(request, exception=None):
    return error_page(request, 400)


def not_found(request, exception=None):
    return error_page(request, 404)


def server_error(request):
    return error_page(request, 500)


def get_only(view):
    """Answer anything but GET with a proper 405 page."""

    def wrapper(request, *args, **kwargs):
        if request.method != "GET":
            return error_page(request, 405, {"Allow": "GET"})
        return view(request, *args, **kwargs)

    wrapper.__name__ = view.__name__
    wrapper.__doc__ = view.__doc__
    return wrapper


# ---------------------------------------------------------------------------
# Rate limiting (django-ratelimit counters, evaluated explicitly inside the views)
# ---------------------------------------------------------------------------
STATUS_RATE = "30/m"
STATUS_FAILED_PER_IP = "10/15m"  # wrong status passwords per client address
STATUS_FAILED_GLOBAL = "30/15m"  # wrong status passwords from anywhere (lock-out against distributed guessing)


def _global_key(group, request):
    return "all"


def _limited(request, group, key, rate, *, increment=True) -> bool:
    return is_ratelimited(request=request, group=group, key=key, rate=rate, method=ALL, increment=increment)


# ---------------------------------------------------------------------------
# Document id validation
# ---------------------------------------------------------------------------
_allowlist_lock = threading.Lock()
_allowlist_cache: dict = {"path": None, "mtime": None, "ids": frozenset()}


def is_listed(document_id: str) -> bool:
    """With DOCUMENT_ALLOWLIST_FILE set, only the listed ids may be served (fails closed)."""
    path = settings.DOCUMENT_ALLOWLIST_FILE
    if not path:
        return True
    try:
        mtime = Path(path).stat().st_mtime
        with _allowlist_lock:
            if _allowlist_cache["path"] != path or _allowlist_cache["mtime"] != mtime:
                lines = (line.strip() for line in Path(path).read_text(encoding="utf-8").splitlines())
                _allowlist_cache.update(
                    path=path, mtime=mtime, ids=frozenset(line for line in lines if line and not line.startswith("#"))
                )
            return document_id in _allowlist_cache["ids"]
    except OSError:
        logger.error("DOCUMENT_ALLOWLIST_FILE %s cannot be read; denying all documents", path)
        return False


def valid_document_id(value: str) -> bool:
    return len(value) <= 64 and re.fullmatch(settings.DOCUMENT_ID_PATTERN, value) is not None


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------
@get_only
@csp_override({})
def download(request):
    """Deliver one public document: /public/download?Q4=<document id> (legacy form)."""
    # Order matters: the per-client limit comes first and the global limit only counts requests that
    # would reach the DMS, so one client sending junk cannot use up the budget of everybody else.
    if _limited(request, "download-ip", "ip", settings.RATE_LIMIT_PER_IP):
        return error_page(request, 429, {"Retry-After": "60"})

    values = request.GET.getlist("Q4")
    if len(values) != 1 or not valid_document_id(values[0]):
        return error_page(request, 400)
    return _deliver(request, values[0])


@csp_override({})
def download_by_id(request, document_id):
    """
    Deliver one public document: /public/download/<document id> (readable form, READABLE_DOWNLOAD_URLS).

    Only ids that fully match DOCUMENT_ID_PATTERN reach this view at all; anything else is handled by
    the catch-all redirect to the DMS web client. While the feature is switched off the request is
    passed to that redirect unchanged (any method), exactly as before this route existed.
    """
    if not settings.READABLE_DOWNLOAD_URLS:
        return redirect_other(request)
    if request.method != "GET":
        return error_page(request, 405, {"Allow": "GET"})
    if _limited(request, "download-ip", "ip", settings.RATE_LIMIT_PER_IP):
        return error_page(request, 429, {"Retry-After": "60"})
    if not valid_document_id(document_id):
        return error_page(request, 400)
    return _deliver(request, document_id)


def _deliver(request, document_id: str):
    """Shared delivery path of both download URLs: allow-list, global limit, DMS fetch, streaming."""
    if not is_listed(document_id):
        logger.info("download doc=%s rejected: not in allow-list", document_id)
        return error_page(request, 404)

    if _limited(request, "download-global", _global_key, settings.RATE_LIMIT_GLOBAL):
        return error_page(request, 429, {"Retry-After": "60"})

    ip = client_ip(request)
    if not gate.acquire(ip):
        return error_page(request, 429, {"Retry-After": "5"})

    def log(outcome, **extra):
        logbook.record(request, client_ip=ip, document_id=document_id, outcome=outcome, **extra)
        logbook.maybe_purge()

    try:
        stream = dms.get_client().fetch(document_id)
    except dms.DocumentUnavailable as exc:
        gate.release(ip)
        logger.info("download doc=%s outcome=%s upstream=%s", document_id, exc.outcome, exc.upstream_status)
        log(exc.outcome, upstream_status=exc.upstream_status)
        return error_page(request, 404)
    except dms.UpstreamUnavailable as exc:
        gate.release(ip)
        logger.warning("download doc=%s outcome=upstream_error: %s", document_id, exc)
        log(DownloadLog.Outcome.UPSTREAM_ERROR, upstream_status=exc.upstream_status)
        return error_page(request, 503, {"Retry-After": "60"})
    except BaseException:
        gate.release(ip)
        raise

    logger.info("download doc=%s outcome=ok blob=%s ms=%d", document_id, stream.blob, stream.duration_ms)
    log(
        DownloadLog.Outcome.OK,
        blob=stream.blob,
        upstream_status=stream.upstream_status,
        duration_ms=stream.duration_ms,
        size=stream.size,
    )
    response = StreamingHttpResponse(GuardedStream(stream, ip), content_type=stream.content_type)
    response["Content-Disposition"] = content_disposition_header(
        settings.CONTENT_DISPOSITION == "attachment", stream.filename
    )
    if stream.size is not None:
        response["Content-Length"] = str(stream.size)
    response["Cache-Control"] = f"public, max-age={settings.CACHE_MAX_AGE}" if settings.CACHE_MAX_AGE else "no-cache"
    return response


# The link form needs form-action 'self' (submitting the search) and script-src 'self' (the
# self-hosted copy-to-clipboard script); everything else stays as strict as the global policy.
LINK_CSP = {
    "default-src": [CSP.NONE],
    "style-src": [CSP.SELF],
    "img-src": [CSP.SELF],
    "script-src": [CSP.SELF],
    "base-uri": [CSP.NONE],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
}


def public_link(request, document_id: str) -> str:
    """Absolute URL of a document: the readable form if enabled, otherwise the legacy ?Q4= form."""
    if settings.READABLE_DOWNLOAD_URLS:
        path = f"/public/download/{quote(document_id, safe='')}"
    else:
        path = f"/public/download?Q4={quote(document_id, safe='')}"
    scheme = "https" if is_https(request) else "http"
    return f"{scheme}://{request.get_host()}{path}"


@get_only
@csp_override(LINK_CSP)
def link_builder(request):
    """
    Form for link creators: /public/link?doc=<id> builds the public link and checks availability.

    LINK_TOOL_ACCESS decides who may use it at all: off (default) answers 404, internal only the
    clients in LINK_ALLOWED_IPS (others get the same 404, before any counter or DMS contact - as
    with the status page), public everyone. The check itself contacts the DMS exactly like a
    download would, so it runs through the same protective path and the same rate-limit groups and
    concurrency budget - it cannot be used to bypass or extend any of them. Every check that
    reaches the DMS is written to the statistics log like a download, marked with origin "check",
    so probing document ids stays visible; the status page counts those checks separately.
    """
    if settings.LINK_TOOL_ACCESS == "off":
        return error_page(request, 404)
    if settings.LINK_TOOL_ACCESS == "internal" and not _client_in_networks(request, settings.LINK_ALLOWED_NETWORKS):
        return error_page(request, 404)
    context = {"document_id": "", "link": ""}
    values = request.GET.getlist("doc")
    if not values:
        return _link_page(request, context)

    # Any request that carries an id counts against the per-client download budget, as with ?Q4=.
    if _limited(request, "download-ip", "ip", settings.RATE_LIMIT_PER_IP):
        return error_page(request, 429, {"Retry-After": "60"})
    if len(values) != 1 or not valid_document_id(values[0]):
        context["invalid_id"] = True
        return _link_page(request, context)

    document_id = values[0]
    context["document_id"] = document_id
    context["link"] = public_link(request, document_id)

    if not is_listed(document_id):
        logger.info("link check doc=%s rejected: not in allow-list", document_id)
        context["available"] = False
        return _link_page(request, context)
    if _limited(request, "download-global", _global_key, settings.RATE_LIMIT_GLOBAL):
        return error_page(request, 429, {"Retry-After": "60"})

    ip = client_ip(request)
    if not gate.acquire(ip):
        return error_page(request, 429, {"Retry-After": "5"})

    def log(outcome, **extra):
        logbook.record(request, client_ip=ip, document_id=document_id, outcome=outcome, origin="check", **extra)
        logbook.maybe_purge()

    try:
        stream = dms.get_client().fetch(document_id)
    except dms.DocumentUnavailable as exc:
        logger.info("link check doc=%s outcome=%s upstream=%s", document_id, exc.outcome, exc.upstream_status)
        log(exc.outcome, upstream_status=exc.upstream_status)
        context["available"] = False
    except dms.UpstreamUnavailable as exc:
        logger.warning("link check doc=%s outcome=upstream_error: %s", document_id, exc)
        log(DownloadLog.Outcome.UPSTREAM_ERROR, upstream_status=exc.upstream_status)
        context["upstream_error"] = True
    else:
        stream.close()  # only the metadata is of interest here, not the body
        logger.info("link check doc=%s outcome=ok blob=%s ms=%d", document_id, stream.blob, stream.duration_ms)
        log(
            DownloadLog.Outcome.OK,
            blob=stream.blob,
            upstream_status=stream.upstream_status,
            duration_ms=stream.duration_ms,
            size=stream.size,
        )
        context.update(
            available=True,
            filename=stream.filename,
            size=stream.size,
            content_type=stream.content_type,
        )
    finally:
        gate.release(ip)
    return _link_page(request, context)


def _link_page(request, context):
    response = render(request, "publicdocs/link.html", context)
    response["Cache-Control"] = "no-store"
    return response


def _status_authorized(request) -> bool:
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "basic":
        return False
    try:
        _, _, password = base64.b64decode(token.strip(), validate=True).decode("utf-8").partition(":")
    except (binascii.Error, UnicodeDecodeError):
        return False
    return hmac.compare_digest(password.encode(), settings.STATUS_PASSWORD.encode())


def _client_in_networks(request, networks) -> bool:
    address = ipaddress.ip_address(client_ip(request))
    return any(address in network for network in networks if network.version == address.version)


STATUS_CHALLENGE = {"WWW-Authenticate": 'Basic realm="Status", charset="UTF-8"'}


@get_only
def status(request):
    """Operational statistics, protected by HTTP Basic auth (any user name, STATUS_PASSWORD) over HTTPS."""
    if not settings.STATUS_PASSWORD:
        return error_page(request, 404)
    # Checked first: addresses outside the allowed networks reach neither the counters nor the password check.
    if settings.STATUS_ALLOWED_NETWORKS and not _client_in_networks(request, settings.STATUS_ALLOWED_NETWORKS):
        return error_page(request, 404)
    if _limited(request, "status", "ip", STATUS_RATE):
        return error_page(request, 429, {"Retry-After": "60"})
    # No challenge over plain HTTP: the browser must never be asked to send the password unencrypted.
    if not settings.STATUS_ALLOW_HTTP and not is_https(request):
        return error_page(request, 403)
    if _limited(request, "status-failed-ip", "ip", STATUS_FAILED_PER_IP, increment=False) or _limited(
        request, "status-failed-global", _global_key, STATUS_FAILED_GLOBAL, increment=False
    ):
        return error_page(request, 429, {"Retry-After": "900"})
    if not request.headers.get("Authorization"):
        return error_page(request, 401, STATUS_CHALLENGE)
    if not _status_authorized(request):
        _limited(request, "status-failed-ip", "ip", STATUS_FAILED_PER_IP)
        _limited(request, "status-failed-global", _global_key, STATUS_FAILED_GLOBAL)
        return error_page(request, 401, STATUS_CHALLENGE)
    try:
        dms_state = dms.get_client().status()
    except ValueError:
        dms_state = None
    response = render(
        request,
        "publicdocs/status.html",
        {
            "stats": logbook.compute_statistics(),
            "dms": dms_state,
            "dms_url": settings.DMS_BASE_URL,
            "link_tool": settings.LINK_TOOL_ACCESS != "off",
        },
    )
    response["Cache-Control"] = "no-store"
    return response


@get_only
def health(request):
    """Liveness probe for Docker; deliberately does not call the DMS."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except DatabaseError:
        return JsonResponse({"status": "error"}, status=503)
    response = JsonResponse({"status": "ok"})
    response["Cache-Control"] = "no-store"
    return response


def _asset_cache_control(request, version: str) -> str:
    """URLs generated by our pages carry ?v=<version>: that content can never change, so cache it for a year."""
    if request.GET.get("v") == version:
        return "public, max-age=31536000, immutable"
    return "public, max-age=300"


@get_only
def logo(request):
    """Serve the mounted logo file (path fixed by LOGO_PATH, never by the request)."""
    found = theme.logo_file()
    if found is None:
        return error_page(request, 404)
    path, content_type, version = found
    try:
        response = FileResponse(path.open("rb"), content_type=content_type)
    except OSError:
        return error_page(request, 404)
    response["Cache-Control"] = _asset_cache_control(request, version)
    if content_type == "image/svg+xml":
        response["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
    return response


@get_only
def theme_css(request):
    css, version = theme.theme_css(settings.PRIMARY_COLOR)
    response = HttpResponse(css, content_type="text/css; charset=utf-8")
    response["Cache-Control"] = _asset_cache_control(request, version)
    return response


def redirect_other(request, path=""):
    """Everything this service does not handle belongs to the DMS web client."""
    target = settings.REDIRECT_BASE_URL + request.get_full_path()
    preserve = request.method not in ("GET", "HEAD")
    redirect_class = HttpResponsePermanentRedirect if settings.REDIRECT_PERMANENT else HttpResponseRedirect
    return redirect_class(target, preserve_request=preserve)
