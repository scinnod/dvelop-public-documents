import time

import httpx
from django.test import SimpleTestCase

from publicdocs import dms

from .helpers import PDF, FakeDms, make_client


class FetchTests(SimpleTestCase):
    def setUp(self):
        self.fake = FakeDms()
        self.client = make_client(self.fake)

    def fetch_body(self, doc="P000012345"):
        stream = self.client.fetch(doc)
        try:
            return stream, b"".join(stream)
        finally:
            stream.close()

    def test_uses_current_main_blob_and_session_bearer(self):
        self.fake.add_pdf()
        stream, body = self.fetch_body()
        self.assertEqual(body, PDF)
        self.assertEqual(
            (stream.blob, stream.content_type, stream.filename), ("main", "application/pdf", "Organigramm.PDF")
        )
        login, doc = self.fake.requests
        self.assertEqual(login.headers["Authorization"], "Bearer test-api-key")
        self.assertEqual(login.headers["Accept"], "application/json")
        self.assertEqual(
            str(doc.url),
            "https://dms.example.org/dms/r/123e4567-e89b-12d3-a456-426614174000/o2/P000012345/v/current/b/main/c",
        )
        self.assertEqual(doc.headers["Authorization"], "Bearer session-1")

    def test_session_is_reused(self):
        self.fake.add_pdf()
        self.fetch_body()
        self.fetch_body()
        self.assertEqual(self.fake.logins, 1)

    def test_expired_session_is_renewed_before_use(self):
        self.fake.add_pdf()
        self.fetch_body()
        self.client._session_expires = time.monotonic() + 5  # inside the safety margin
        self.fetch_body()
        self.assertEqual(self.fake.logins, 2)

    def test_rejected_session_triggers_one_relogin(self):
        self.fake.add_pdf()
        self.fetch_body()
        self.fake.valid_sessions.clear()  # server forgot our session
        self.fetch_body()
        self.assertEqual(self.fake.logins, 2)

    def test_persistent_401_is_an_upstream_error(self):
        self.fake.add_pdf()
        self.client._ensure_session()
        original = self.fake.handler

        def always_401(request):
            if request.url.path == "/identityprovider/login":
                return original(request)
            return httpx.Response(401)

        client = make_client(self.fake)
        client._http = httpx.Client(transport=httpx.MockTransport(always_401))
        with self.assertRaises(dms.UpstreamUnavailable):
            client.fetch("P000012345")

    def test_redirect_to_login_page_counts_as_expired_session(self):
        self.fake.add_pdf()
        self.fetch_body()
        self.fake.valid_sessions.clear()
        original = self.fake.handler
        calls = []

        def redirecting(request):
            calls.append(request)
            if request.url.path.startswith("/dms") and request.headers["Authorization"] == "Bearer session-1":
                return httpx.Response(302, headers={"Location": "/identityprovider/login"})
            return original(request)

        self.client._http = httpx.Client(transport=httpx.MockTransport(redirecting))
        _, body = self.fetch_body()
        self.assertEqual(body, PDF)
        self.assertEqual(self.fake.logins, 2)

    def test_failed_login_is_not_retried_immediately(self):
        self.fake.login_status = 500
        for _ in range(3):
            with self.assertRaises(dms.UpstreamUnavailable):
                self.client.fetch("P000012345")
        self.assertEqual(len(self.fake.requests), 1)
        self.assertIsNotNone(self.client.status()["last_login_error"])

    def test_username_password_login(self):
        client = make_client(self.fake, api_key="", username="user", password="secret")
        self.fake.add_pdf()
        stream = client.fetch("P000012345")
        stream.close()
        self.assertTrue(self.fake.requests[0].headers["Authorization"].startswith("Basic "))

    def test_falls_back_to_generated_pdf(self):
        self.fake.add_other(
            "P000012345", "main", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
        self.fake.add_pdf(blob="p1", filename="Antrag.pdf")
        stream, _ = self.fetch_body()
        self.assertEqual(stream.blob, "p1")

    def test_falls_back_when_original_is_forbidden(self):
        self.fake.add_status("P000012345", "main", 403)
        self.fake.add_pdf(blob="p1")
        stream, _ = self.fetch_body()
        self.assertEqual(stream.blob, "p1")

    def test_unsupported_type_without_pdf_rendition(self):
        self.fake.add_other("P000012345", "main", "application/zip")
        with self.assertRaises(dms.DocumentUnavailable) as ctx:
            self.client.fetch("P000012345")
        self.assertEqual(ctx.exception.outcome, "unsupported_type")

    def test_unknown_document(self):
        with self.assertRaises(dms.DocumentUnavailable) as ctx:
            self.client.fetch("P000000001")
        self.assertEqual((ctx.exception.outcome, ctx.exception.upstream_status), ("not_found", 404))

    def test_forbidden_document(self):
        self.fake.add_status("P000012345", "main", 403)
        self.fake.add_status("P000012345", "p1", 403)
        with self.assertRaises(dms.DocumentUnavailable) as ctx:
            self.client.fetch("P000012345")
        self.assertEqual(ctx.exception.outcome, "forbidden")

    def test_server_error_and_network_error(self):
        self.fake.add_status("P000012345", "main", 500)
        with self.assertRaises(dms.UpstreamUnavailable):
            self.client.fetch("P000012345")
        self.fake.network_error = True
        self.client._session_id = None
        with self.assertRaises(dms.UpstreamUnavailable):
            self.client.fetch("P000012345")

    def test_content_type_parameters_are_ignored(self):
        self.fake.documents[("P000012345", "main")] = httpx.Response(
            200, content=PDF, headers={"Content-Type": "Application/PDF; charset=binary"}
        )
        stream, _ = self.fetch_body()
        self.assertEqual(stream.content_type, "application/pdf")


class FilenameTests(SimpleTestCase):
    def test_plain_and_quoted(self):
        self.assertEqual(dms.parse_filename('attachment; filename="a b.pdf"', "x.pdf"), "a b.pdf")

    def test_rfc2231_unicode(self):
        self.assertEqual(
            dms.parse_filename("attachment; filename*=UTF-8''Satzung%20%C3%BCber.pdf", "x.pdf"), "Satzung über.pdf"
        )

    def test_path_and_control_characters_are_removed(self):
        self.assertEqual(dms.parse_filename('attachment; filename="../../etc/pass\\wd"', "x.pdf"), "wd")
        self.assertEqual(dms.parse_filename('attachment; filename="a\x01b<c>.pdf"', "x.pdf"), "a_b_c_.pdf")

    def test_fallbacks(self):
        self.assertEqual(dms.parse_filename(None, "x.pdf"), "x.pdf")
        self.assertEqual(dms.parse_filename("attachment", "x.pdf"), "x.pdf")
        self.assertEqual(dms.parse_filename('attachment; filename=".."', "x.pdf"), "x.pdf")
