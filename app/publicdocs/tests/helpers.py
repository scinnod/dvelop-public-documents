"""Shared test helpers: a fake d.velop DMS and a base test case wiring it into the app."""

import re
from datetime import UTC, datetime, timedelta

import httpx
from django.core.cache import cache
from django.test import TestCase

from publicdocs import dms, logbook
from publicdocs.downloads import gate

REPO = "123e4567-e89b-12d3-a456-426614174000"
API_KEY = "test-api-key"
PDF = b"%PDF-1.7\n" + b"x" * 2000
_DOC_URL = re.compile(rf"/dms/r/{REPO}/o2/(?P<doc>[^/]+)/v/current/b/(?P<blob>[^/]+)/c")


class FakeDms:
    """Behaves like the parts of the DMS/IdentityProvider the proxy talks to."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.documents: dict[tuple[str, str], httpx.Response] = {}
        self.login_status = 200
        self.session_lifetime = timedelta(hours=8)
        self.logins = 0
        self.valid_sessions: set[str] = set()
        self.network_error = False

    def add_pdf(self, doc="P000012345", blob="main", filename="Organigramm.PDF", body=PDF):
        self.documents[(doc, blob)] = httpx.Response(
            200,
            content=body,
            headers={
                "Content-Type": "application/pdf",
                "Content-Length": str(len(body)),
                "Content-Disposition": f'attachment; filename="{filename}"',
            },
        )

    def add_status(self, doc, blob, status, content_type="application/json"):
        self.documents[(doc, blob)] = httpx.Response(status, content=b"{}", headers={"Content-Type": content_type})

    def add_other(self, doc, blob, content_type, body=b"PK\x03\x04"):
        self.documents[(doc, blob)] = httpx.Response(200, content=body, headers={"Content-Type": content_type})

    def document_requests(self):
        return [r for r in self.requests if r.url.path != "/identityprovider/login"]

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.network_error:
            raise httpx.ConnectError("boom", request=request)
        if request.url.path == "/identityprovider/login":
            return self._login(request)
        match = _DOC_URL.fullmatch(request.url.path)
        auth = request.headers.get("Authorization", "")
        if not match or not auth.startswith("Bearer ") or auth[7:] not in self.valid_sessions:
            return httpx.Response(401 if match else 404)
        response = self.documents.get((match["doc"], match["blob"]))
        return response if response is not None else httpx.Response(404, json={"reason": "not found"})

    def _login(self, request):
        if self.login_status != 200:
            return httpx.Response(self.login_status)
        if request.headers.get("Authorization") not in (f"Bearer {API_KEY}", "Basic dXNlcjpzZWNyZXQ="):
            return httpx.Response(401)
        self.logins += 1
        session = f"session-{self.logins}"
        self.valid_sessions.add(session)
        expire = (datetime.now(UTC) + self.session_lifetime).isoformat().replace("+00:00", "Z")
        return httpx.Response(200, json={"AuthSessionId": session, "Expire": expire})


def make_client(fake: FakeDms, **overrides) -> dms.DmsClient:
    options = {"base_url": "https://dms.example.org", "repository_id": REPO, "api_key": API_KEY}
    options.update(overrides)
    return dms.DmsClient(transport=httpx.MockTransport(fake.handler), **options)


class DmsTestCase(TestCase):
    def setUp(self):
        self.fake = FakeDms()
        self.dms_client = make_client(self.fake)
        dms.reset_client(self.dms_client)
        self.addCleanup(dms.reset_client, None)
        cache.clear()
        logbook.reset_purge_timer()
        gate.reset()

    def get_body(self, response) -> bytes:
        body = b"".join(response.streaming_content)
        response.close()
        return body
