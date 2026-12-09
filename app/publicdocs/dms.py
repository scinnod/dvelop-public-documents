"""
Minimal client for the d.velop DMS app REST API.

API documentation (d.velop developer portal): https://help.d-velop.de/dev/documentation/
  - IdentityProvider app (login, API keys, AuthSessionId): https://help.d-velop.de/dev/documentation/identityprovider
  - DMS app (DMS objects, ``mainblobcontent`` / ``pdfblobcontent`` links): https://help.d-velop.de/dev/documentation/documentapp-api-definition

Authentication (IdentityProvider app):
  GET {base}/identityprovider/login   with ``Authorization: Bearer <API key>``
  -> {"authSessionId": "...", "expire": "<ISO 8601>"}
The AuthSessionId is then sent as ``Authorization: Bearer <AuthSessionId>``.
Username/password (HTTP Basic against the same route) is supported as fallback.

Document download (DMS app):
  GET {base}/dms/r/{repository}/o2/{document}/v/current/b/main/c   original file
  GET {base}/dms/r/{repository}/o2/{document}/v/current/b/p1/c     generated PDF
"""

import logging
import re
import ssl
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import Message
from urllib.parse import quote

import httpx
from django.conf import settings

logger = logging.getLogger(__name__)

USER_AGENT = "dvelop-public-documents/1.0"
CHUNK_SIZE = 64 * 1024
_FILENAME_UNSAFE = re.compile(r'[\x00-\x1f\x7f"<>:*?|]')


class DmsError(Exception):
    pass


class DocumentUnavailable(DmsError):
    """The DMS answered, but the document cannot be delivered. ``outcome`` is a DownloadLog outcome."""

    def __init__(self, outcome: str, upstream_status: int | None = None):
        super().__init__(outcome)
        self.outcome = outcome
        self.upstream_status = upstream_status


class UpstreamUnavailable(DmsError):
    """Login failed, DMS unreachable or answered with an unexpected status."""

    def __init__(self, message: str, upstream_status: int | None = None):
        super().__init__(message)
        self.upstream_status = upstream_status


def parse_filename(header: str | None, fallback: str) -> str:
    """Extract a safe file name from a Content-Disposition header."""
    name = None
    if header:
        try:
            message = Message()
            message["content-disposition"] = header
            name = message.get_filename()
        except Exception:
            name = None
    if not name:
        return fallback
    name = _FILENAME_UNSAFE.sub("_", str(name).replace("\\", "/").rsplit("/", 1)[-1]).strip(" .")
    return name[:120] or fallback


@dataclass
class DocumentStream:
    """An open, streaming DMS response. Iterating yields the body; ``close`` is idempotent."""

    document_id: str
    blob: str
    content_type: str
    filename: str
    size: int | None
    upstream_status: int
    duration_ms: int
    _response: httpx.Response

    def __iter__(self) -> Iterator[bytes]:
        try:
            yield from self._response.iter_bytes(CHUNK_SIZE)
        except httpx.HTTPError as exc:
            logger.warning("DMS stream for %s aborted: %s", self.document_id, type(exc).__name__)
            raise
        finally:
            self.close()

    def close(self) -> None:
        self._response.close()


class DmsClient:
    SESSION_MARGIN = 60  # seconds before expiry at which a new session is requested
    DEFAULT_SESSION_TTL = 600
    LOGIN_COOLDOWN = 5  # seconds during which failed logins are not retried

    def __init__(
        self,
        *,
        base_url: str,
        repository_id: str,
        api_key: str = "",
        username: str = "",
        password: str = "",
        verify: bool = True,
        ca_bundle: str = "",
        connect_timeout: float = 5.0,
        read_timeout: float = 30.0,
        blob_order: list[str] | None = None,
        allowed_content_types: list[str] | None = None,
        transport: httpx.BaseTransport | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.repository_id = repository_id
        self._api_key = api_key
        self._basic = (username, password) if username and password else None
        if not (api_key or self._basic):
            raise ValueError("Either an API key or username and password is required.")
        self.blob_order = blob_order or ["main", "p1"]
        self.allowed_content_types = [t.lower() for t in (allowed_content_types or ["application/pdf"])]
        tls = ssl.create_default_context(cafile=ca_bundle) if (verify and ca_bundle) else verify
        self._http = httpx.Client(
            verify=tls,
            transport=transport,
            timeout=httpx.Timeout(read_timeout, connect=connect_timeout),
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=8),
            follow_redirects=False,
            headers={"User-Agent": USER_AGENT},
        )
        self._lock = threading.Lock()
        self._session_id: str | None = None
        self._session_expires = 0.0  # time.monotonic() based
        self._login_blocked_until = 0.0
        self.last_login_ok: datetime | None = None
        self.last_login_error: tuple[datetime, str] | None = None

    # ------------------------------------------------------------------
    # session handling
    # ------------------------------------------------------------------
    def _session_valid(self) -> bool:
        return bool(self._session_id) and time.monotonic() < self._session_expires - self.SESSION_MARGIN

    def _ensure_session(self) -> str:
        with self._lock:
            if self._session_valid():
                return self._session_id  # type: ignore[return-value]
            if time.monotonic() < self._login_blocked_until:
                raise UpstreamUnavailable("DMS login failed recently; waiting before retrying")
            return self._login()

    def _invalidate(self, session_id: str) -> None:
        with self._lock:
            if self._session_id == session_id:
                self._session_id = None

    def _login_failed(self, reason: str, status: int | None = None) -> UpstreamUnavailable:
        self._login_blocked_until = time.monotonic() + self.LOGIN_COOLDOWN
        self.last_login_error = (datetime.now(UTC), reason)
        logger.error("DMS login failed: %s", reason)
        return UpstreamUnavailable(f"DMS login failed: {reason}", status)

    def _login(self) -> str:
        headers = {"Accept": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        try:
            response = self._http.get(
                f"{self.base_url}/identityprovider/login",
                headers=headers,
                auth=None if self._api_key else self._basic,
            )
        except httpx.HTTPError as exc:
            raise self._login_failed(type(exc).__name__) from exc
        if response.status_code != 200:
            raise self._login_failed(f"HTTP {response.status_code}", response.status_code)
        try:
            data = {str(k).lower(): v for k, v in response.json().items()}
            session_id = str(data["authsessionid"])
        except (ValueError, KeyError, AttributeError) as exc:
            raise self._login_failed("unexpected login response") from exc

        ttl = self.DEFAULT_SESSION_TTL
        try:
            expire = datetime.fromisoformat(str(data["expire"]).replace("Z", "+00:00"))
            if expire.tzinfo is None:
                expire = expire.replace(tzinfo=UTC)
            ttl = max(1.0, (expire - datetime.now(UTC)).total_seconds())
        except (KeyError, ValueError):
            logger.warning("DMS login response has no usable expiry; assuming %s s", ttl)
        self._session_id = session_id
        self._session_expires = time.monotonic() + ttl
        self.last_login_ok = datetime.now(UTC)
        logger.info("DMS session established (valid for %d s)", ttl)
        return session_id

    # ------------------------------------------------------------------
    # document access
    # ------------------------------------------------------------------
    def _blob_url(self, document_id: str, blob: str) -> str:
        return (
            f"{self.base_url}/dms/r/{quote(self.repository_id, safe='')}"
            f"/o2/{quote(document_id, safe='')}/v/current/b/{blob}/c"
        )

    def _open_blob(self, document_id: str, blob: str) -> httpx.Response:
        url = self._blob_url(document_id, blob)
        for attempt in (0, 1):
            session_id = self._ensure_session()
            request = self._http.build_request(
                "GET",
                url,
                headers={
                    "Authorization": f"Bearer {session_id}",
                    "Accept": "application/pdf, */*;q=0.5",
                    "Accept-Encoding": "identity",
                },
            )
            try:
                response = self._http.send(request, stream=True)
            except httpx.HTTPError as exc:
                raise UpstreamUnavailable(f"DMS request failed: {type(exc).__name__}") from exc
            # An expired session is answered with 401 or a redirect to the login page.
            if response.status_code == 401 or 300 <= response.status_code < 400:
                response.close()
                self._invalidate(session_id)
                if attempt == 0:
                    continue
                raise UpstreamUnavailable("DMS rejected the session", response.status_code)
            return response
        raise AssertionError("unreachable")  # pragma: no cover

    def fetch(self, document_id: str) -> DocumentStream:
        """Open the first deliverable blob of the document or raise a DmsError."""
        forbidden = unsupported = False
        last_status: int | None = None
        for blob in self.blob_order:
            started = time.monotonic()
            response = self._open_blob(document_id, blob)
            duration_ms = int((time.monotonic() - started) * 1000)
            status = response.status_code
            last_status = status
            if status == 200:
                content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
                if content_type in self.allowed_content_types:
                    length = response.headers.get("content-length", "")
                    return DocumentStream(
                        document_id=document_id,
                        blob=blob,
                        content_type=content_type,
                        filename=parse_filename(response.headers.get("content-disposition"), f"{document_id}.pdf"),
                        size=int(length) if length.isdigit() and not response.headers.get("content-encoding") else None,
                        upstream_status=status,
                        duration_ms=duration_ms,
                        _response=response,
                    )
                response.close()
                unsupported = True
                continue
            response.close()
            if status == 403:
                forbidden = True
            elif status not in (400, 404, 410):
                raise UpstreamUnavailable(f"DMS answered HTTP {status}", status)
        outcome = "unsupported_type" if unsupported else "forbidden" if forbidden else "not_found"
        raise DocumentUnavailable(outcome, last_status)

    def status(self) -> dict:
        return {
            "session_active": self._session_valid(),
            "last_login_ok": self.last_login_ok,
            "last_login_error": self.last_login_error,
        }


_client: DmsClient | None = None
_client_lock = threading.Lock()


def get_client() -> DmsClient:
    global _client
    with _client_lock:
        if _client is None:
            _client = DmsClient(
                base_url=settings.DMS_BASE_URL,
                repository_id=settings.DMS_REPOSITORY_ID,
                api_key=settings.DMS_API_KEY,
                username=settings.DMS_USERNAME,
                password=settings.DMS_PASSWORD,
                verify=settings.DMS_VERIFY_TLS,
                ca_bundle=settings.DMS_CA_BUNDLE,
                connect_timeout=settings.DMS_CONNECT_TIMEOUT,
                read_timeout=settings.DMS_READ_TIMEOUT,
                blob_order=settings.DMS_BLOB_ORDER,
                allowed_content_types=settings.ALLOWED_CONTENT_TYPES,
            )
        return _client


def reset_client(client: DmsClient | None = None) -> None:
    """Replace (or drop) the process-wide client; used by tests."""
    global _client
    with _client_lock:
        _client = client
