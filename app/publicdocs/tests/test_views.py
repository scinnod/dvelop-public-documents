import base64
import ipaddress
import tempfile
from datetime import timedelta
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone

from publicdocs.models import DownloadLog

from .helpers import PDF, DmsTestCase

DOC = "P000012345"
URL = "/public/download"


def basic(password, user="admin"):
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


class DownloadTests(DmsTestCase):
    def test_delivers_pdf_like_the_legacy_portal(self):
        self.fake.add_pdf(DOC, filename="Organigramm-P.PDF")
        response = self.client.get(URL, {"Q4": DOC})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.get_body(response), PDF)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertEqual(response["Content-Disposition"], 'attachment; filename="Organigramm-P.PDF"')
        self.assertEqual(response["Content-Length"], str(len(PDF)))
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertNotIn("Content-Security-Policy", response)

    def test_trailing_slash_variant_used_by_legacy_links(self):
        self.fake.add_pdf(DOC)
        self.assertEqual(self.client.get(URL + "/", {"Q4": DOC}).status_code, 200)

    @override_settings(CONTENT_DISPOSITION="inline")
    def test_inline_mode(self):
        self.fake.add_pdf(DOC)
        self.assertTrue(self.client.get(URL, {"Q4": DOC})["Content-Disposition"].startswith("inline"))

    def test_upstream_secrets_and_headers_are_not_leaked(self):
        self.fake.add_pdf(DOC)
        response = self.client.get(URL, {"Q4": DOC})
        self.assertNotIn("Set-Cookie", response)
        self.assertNotIn("Authorization", response)
        self.get_body(response)

    def test_successful_download_is_logged(self):
        self.fake.add_pdf(DOC)
        response = self.client.get(
            URL, {"Q4": DOC}, HTTP_REFERER="https://www.jade-hs.de/seite?x=secret", REMOTE_ADDR="203.0.113.77"
        )
        self.get_body(response)
        row = DownloadLog.objects.get()
        self.assertEqual((row.document_id, row.outcome, row.blob, row.upstream_status), (DOC, "ok", "main", 200))
        self.assertEqual(row.referrer, "https://www.jade-hs.de/seite?x=secret")
        self.assertEqual(row.size_bytes, len(PDF))
        self.assertEqual(row.ip, "")

    @override_settings(LOG_IP_ENABLED=True, LOG_IPV4_PREFIX=24)
    def test_masked_ip_is_logged_when_enabled(self):
        self.fake.add_pdf(DOC)
        self.get_body(self.client.get(URL, {"Q4": DOC}, REMOTE_ADDR="203.0.113.77"))
        self.assertEqual(DownloadLog.objects.get().ip, "203.0.113.0")

    def test_unknown_document_shows_404_page_and_is_logged(self):
        response = self.client.get(URL, {"Q4": "P000000001"})
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "Dokument nicht verfügbar", status_code=404)
        self.assertEqual(DownloadLog.objects.get().outcome, "not_found")

    def test_forbidden_document_looks_like_unknown_to_the_visitor(self):
        self.fake.add_status(DOC, "main", 403)
        self.fake.add_status(DOC, "p1", 403)
        response = self.client.get(URL, {"Q4": DOC})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(DownloadLog.objects.get().outcome, "forbidden")

    def test_dms_error_gives_503_with_retry_after(self):
        self.fake.add_status(DOC, "main", 500)
        response = self.client.get(URL, {"Q4": DOC})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response["Retry-After"], "60")
        self.assertEqual(DownloadLog.objects.get().outcome, "upstream_error")

    def test_dms_login_failure_gives_503(self):
        self.fake.login_status = 401
        self.assertEqual(self.client.get(URL, {"Q4": DOC}).status_code, 503)

    def test_non_pdf_is_not_delivered_by_default(self):
        self.fake.add_other(DOC, "main", "text/html", b"<script>alert(1)</script>")
        response = self.client.get(URL, {"Q4": DOC})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(DownloadLog.objects.get().outcome, "unsupported_type")

    def test_only_get_is_allowed(self):
        response = self.client.post(URL, {"Q4": DOC})
        self.assertEqual(response.status_code, 405)
        self.assertEqual(response["Allow"], "GET")
        self.assertEqual(self.fake.requests, [])


class ReadableUrlTests(DmsTestCase):
    """The readable URL form /public/download/<id> (opt-in via READABLE_DOWNLOAD_URLS)."""

    @override_settings(READABLE_DOWNLOAD_URLS=True)
    def test_serves_the_document_like_the_legacy_url(self):
        self.fake.add_pdf(DOC, filename="Organigramm-P.PDF")
        response = self.client.get(f"/public/download/{DOC}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.get_body(response), PDF)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertEqual(response["Content-Disposition"], 'attachment; filename="Organigramm-P.PDF"')
        self.assertEqual(response["Content-Length"], str(len(PDF)))
        row = DownloadLog.objects.get()
        self.assertEqual((row.document_id, row.outcome, row.blob), (DOC, "ok", "main"))

    @override_settings(READABLE_DOWNLOAD_URLS=True)
    def test_trailing_slash_variant(self):
        self.fake.add_pdf(DOC)
        self.assertEqual(self.client.get(f"/public/download/{DOC}/").status_code, 200)

    def test_disabled_by_default_the_path_is_redirected_to_the_dms(self):
        for method in ("get", "post"):
            response = getattr(self.client, method)(f"/public/download/{DOC}")
            self.assertEqual(response.status_code, 302 if method == "get" else 307, method)
            self.assertEqual(response["Location"], f"https://dms.example.org/public/download/{DOC}")
        self.assertEqual(self.fake.requests, [])

    @override_settings(READABLE_DOWNLOAD_URLS=True)
    def test_ids_that_do_not_match_the_pattern_are_redirected_to_the_dms(self):
        for path in [
            f"/public/download/{DOC.lower()}",
            "/public/download/XYZ",
            "/public/download/P1",
            f"/public/download/{DOC}%2fx",  # decoded to a slash: no id of its own
            "/public/download//",
            "/public/download/../identityprovider/login",
        ]:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 302, path)
            self.assertTrue(response["Location"].startswith("https://dms.example.org/public/download/"), path)
        self.assertEqual(self.fake.requests, [])

    @override_settings(READABLE_DOWNLOAD_URLS=True, RATE_LIMIT_PER_IP="2/d")
    def test_both_url_forms_share_one_per_client_budget(self):
        self.fake.add_pdf(DOC)
        self.get_body(self.client.get(URL, {"Q4": DOC}))
        self.get_body(self.client.get(f"/public/download/{DOC}"))
        self.assertEqual(self.client.get(f"/public/download/{DOC}").status_code, 429)
        self.assertEqual(self.client.get(URL, {"Q4": DOC}).status_code, 429)

    @override_settings(READABLE_DOWNLOAD_URLS=True)
    def test_unknown_document_and_dms_error_behave_like_the_legacy_url(self):
        self.assertEqual(self.client.get(f"/public/download/{DOC}").status_code, 404)
        self.assertEqual(DownloadLog.objects.get().outcome, "not_found")
        self.fake.add_status(DOC, "main", 500)
        response = self.client.get(f"/public/download/{DOC}")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response["Retry-After"], "60")

    @override_settings(READABLE_DOWNLOAD_URLS=True)
    def test_only_get_is_allowed(self):
        response = self.client.post(f"/public/download/{DOC}")
        self.assertEqual(response.status_code, 405)
        self.assertEqual(response["Allow"], "GET")
        self.assertEqual(self.fake.requests, [])


class InvalidInputTests(DmsTestCase):
    def assert_rejected(self, query):
        response = self.client.get(URL, query)
        self.assertEqual(response.status_code, 400, query)
        self.assertEqual(self.fake.requests, [], "DMS must not be contacted for invalid input")
        self.assertEqual(DownloadLog.objects.count(), 0)

    def test_rejects_malformed_ids(self):
        for value in [
            "",
            "p000015765",
            "P1",
            "P00001234500000000000",
            "../../identityprovider/login",
            "P000012345/../x",
            "P000012345?x=1",
            "P000012345%0d%0aX-Evil:1",
            "P000012345\n",
            " P000012345",
            "P000012345 ",
            "%00",
            "P00001234é",
        ]:
            self.assert_rejected({"Q4": value})

    def test_rejects_missing_or_repeated_parameter(self):
        self.assert_rejected({})
        self.assert_rejected({"id": DOC})
        self.assert_rejected({"Q4": [DOC, "P000000002"]})

    def test_id_pattern_is_configurable(self):
        self.fake.add_pdf("12345")
        with override_settings(DOCUMENT_ID_PATTERN=r"[0-9]{5}"):
            self.assertEqual(self.client.get(URL, {"Q4": "12345"}).status_code, 200)
            self.fake.requests.clear()
            DownloadLog.objects.all().delete()
            self.assert_rejected({"Q4": DOC})


class AllowListTests(DmsTestCase):
    def test_only_listed_documents_are_served(self):
        self.fake.add_pdf(DOC)
        self.fake.add_pdf("P000012346")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "allow.txt")
            path.write_text("# public documents\nP000012345\n\n")
            with override_settings(DOCUMENT_ALLOWLIST_FILE=str(path)):
                self.get_body(self.client.get(URL, {"Q4": DOC}))
                self.assertEqual(self.client.get(URL, {"Q4": "P000012346"}).status_code, 404)
                self.assertEqual(len(self.fake.document_requests()), 1)

    def test_missing_list_denies_everything(self):
        self.fake.add_pdf(DOC)
        with override_settings(DOCUMENT_ALLOWLIST_FILE="/nonexistent/allow.txt"):
            self.assertEqual(self.client.get(URL, {"Q4": DOC}).status_code, 404)


class RateLimitTests(DmsTestCase):
    @override_settings(RATE_LIMIT_PER_IP="3/d", TRUSTED_PROXY_COUNT=1)
    def test_limit_is_per_client_address_behind_the_proxy(self):
        self.fake.add_pdf(DOC)
        for _ in range(3):
            self.get_body(self.client.get(URL, {"Q4": DOC}, HTTP_X_FORWARDED_FOR="198.51.100.1"))
        limited = self.client.get(URL, {"Q4": DOC}, HTTP_X_FORWARDED_FOR="198.51.100.1")
        self.assertEqual(limited.status_code, 429)
        self.assertEqual(limited["Retry-After"], "60")
        # A client cannot evade the limit by forging the left side of X-Forwarded-For ...
        forged = self.client.get(URL, {"Q4": DOC}, HTTP_X_FORWARDED_FOR="9.9.9.9, 198.51.100.1")
        self.assertEqual(forged.status_code, 429)
        # ... and other visitors are unaffected.
        self.get_body(self.client.get(URL, {"Q4": DOC}, HTTP_X_FORWARDED_FOR="198.51.100.2"))

    @override_settings(RATE_LIMIT_PER_IP="1000/d", RATE_LIMIT_GLOBAL="2/d")
    def test_global_limit_protects_the_dms(self):
        self.fake.add_pdf(DOC)
        for ip in ("198.51.100.1", "198.51.100.2"):
            self.get_body(self.client.get(URL, {"Q4": DOC}, REMOTE_ADDR=ip))
        self.assertEqual(self.client.get(URL, {"Q4": DOC}, REMOTE_ADDR="198.51.100.3").status_code, 429)

    @override_settings(RATE_LIMIT_PER_IP="1/d")
    def test_rate_limited_requests_are_not_logged(self):
        self.fake.add_pdf(DOC)
        self.get_body(self.client.get(URL, {"Q4": DOC}))
        self.client.get(URL, {"Q4": DOC})
        self.assertEqual(DownloadLog.objects.count(), 1)

    @override_settings(RATE_LIMIT_PER_IP="5/d", RATE_LIMIT_GLOBAL="5/d")
    def test_junk_from_one_client_cannot_use_up_the_global_budget(self):
        self.fake.add_pdf(DOC)
        for _ in range(50):
            self.client.get(URL, {"Q4": "junk"}, REMOTE_ADDR="198.51.100.1")
        self.get_body(self.client.get(URL, {"Q4": DOC}, REMOTE_ADDR="198.51.100.2"))


class TransferLoggingTests(DmsTestCase):
    def test_completed_download_is_logged_with_size(self):
        self.fake.add_pdf(DOC)
        with self.assertLogs("publicdocs.downloads", "INFO") as logs:
            self.get_body(self.client.get(URL, {"Q4": DOC}))
        self.assertTrue(any(f"completed bytes={len(PDF)}" in line for line in logs.output))

    def test_client_disconnect_is_logged_as_incomplete(self):
        self.fake.add_pdf(DOC, body=b"%PDF" + b"x" * 300_000)
        response = self.client.get(URL, {"Q4": DOC})
        with self.assertLogs("publicdocs.downloads", "WARNING") as logs:
            next(iter(response.streaming_content))  # client reads one chunk ...
            response.close()  # ... and goes away
        self.assertTrue(any("incomplete" in line and "of 300004 bytes" in line for line in logs.output))


class ConcurrencyTests(DmsTestCase):
    @override_settings(MAX_CONCURRENT_PER_IP=1)
    def test_one_client_cannot_hold_many_downloads(self):
        self.fake.add_pdf(DOC)
        first = self.client.get(URL, {"Q4": DOC}, REMOTE_ADDR="198.51.100.1")
        blocked = self.client.get(URL, {"Q4": DOC}, REMOTE_ADDR="198.51.100.1")
        self.assertEqual((first.status_code, blocked.status_code), (200, 429))
        self.assertEqual(blocked["Retry-After"], "5")
        self.get_body(self.client.get(URL, {"Q4": DOC}, REMOTE_ADDR="198.51.100.2"))  # other clients are fine
        self.get_body(first)  # finishing the first download frees the slot
        self.get_body(self.client.get(URL, {"Q4": DOC}, REMOTE_ADDR="198.51.100.1"))

    @override_settings(MAX_CONCURRENT_DOWNLOADS=1)
    def test_total_number_of_downloads_is_capped(self):
        self.fake.add_pdf(DOC)
        first = self.client.get(URL, {"Q4": DOC}, REMOTE_ADDR="198.51.100.1")
        self.assertEqual(self.client.get(URL, {"Q4": DOC}, REMOTE_ADDR="198.51.100.2").status_code, 429)
        first.close()  # an abandoned download that never started streaming also frees its slot
        self.get_body(self.client.get(URL, {"Q4": DOC}, REMOTE_ADDR="198.51.100.2"))

    @override_settings(MAX_CONCURRENT_PER_IP=1)
    def test_slot_is_released_when_the_dms_has_no_document_or_fails(self):
        self.client.get(URL, {"Q4": "P000099999"})
        self.fake.add_status(DOC, "main", 500)
        self.client.get(URL, {"Q4": DOC})
        self.fake.add_pdf("P000012346")
        self.get_body(self.client.get(URL, {"Q4": "P000012346"}))

    @override_settings(DOWNLOAD_MAX_SECONDS=-1)
    def test_transfers_are_cut_off_after_the_time_limit(self):
        body = b"%PDF" + b"x" * 300_000
        self.fake.add_pdf(DOC, body=body)
        with self.assertLogs("publicdocs.downloads", "WARNING") as logs:
            received = self.get_body(self.client.get(URL, {"Q4": DOC}))
        self.assertLess(len(received), len(body))
        self.assertTrue(any("cut off" in line for line in logs.output))
        self.assertTrue(any("incomplete" in line for line in logs.output))
        self.get_body(self.client.get(URL, {"Q4": DOC}))  # the slot was given back


class PurgeTests(DmsTestCase):
    def make_old_row(self, days):
        row = DownloadLog.objects.create(document_id=DOC, outcome="ok")
        DownloadLog.objects.filter(pk=row.pk).update(timestamp=timezone.now() - timedelta(days=days))

    @override_settings(LOG_RETENTION_DAYS=30)
    def test_old_rows_are_purged_by_ordinary_requests(self):
        self.make_old_row(31)
        self.make_old_row(29)
        self.fake.add_pdf(DOC)
        self.get_body(self.client.get(URL, {"Q4": DOC}))
        self.assertEqual(DownloadLog.objects.count(), 2)  # 29 days old + the new one
        self.assertFalse(DownloadLog.objects.filter(timestamp__lt=timezone.now() - timedelta(days=30)).exists())

    @override_settings(LOG_RETENTION_DAYS=30)
    def test_purge_runs_at_most_once_per_interval(self):
        self.fake.add_pdf(DOC)
        self.get_body(self.client.get(URL, {"Q4": DOC}))
        self.make_old_row(100)
        self.get_body(self.client.get(URL, {"Q4": DOC}))
        self.assertEqual(DownloadLog.objects.count(), 3)

    @override_settings(LOG_MAX_ROWS=5)
    def test_row_limit_removes_failed_requests_first_then_the_oldest(self):
        now = timezone.now()
        for age, outcome in [
            (9, "ok"),
            (8, "not_found"),
            (7, "ok"),
            (6, "not_found"),
            (5, "ok"),
            (4, "not_found"),
            (3, "ok"),
            (2, "not_found"),
            (1, "ok"),
        ]:
            row = DownloadLog.objects.create(document_id=DOC, outcome=outcome)
            DownloadLog.objects.filter(pk=row.pk).update(timestamp=now - timedelta(days=age))
        from publicdocs.logbook import purge_old_logs

        purge_old_logs()
        self.assertEqual(DownloadLog.objects.count(), 5)
        self.assertFalse(DownloadLog.objects.exclude(outcome="ok").exists())

    @override_settings(LOG_MAX_ROWS=2)
    def test_row_limit_is_checked_early_after_many_writes(self):
        from unittest import mock

        from publicdocs import logbook

        self.fake.add_pdf(DOC)
        with mock.patch.object(logbook, "PURGE_EVERY_N_WRITES", 2):
            for _ in range(3):
                self.get_body(self.client.get(URL, {"Q4": DOC}))
        self.assertEqual(DownloadLog.objects.count(), 2)

    @override_settings(LOG_RETENTION_DAYS=30)
    def test_management_command(self):
        self.make_old_row(31)
        call_command("purge_logs", stdout=StringIO())
        self.assertEqual(DownloadLog.objects.count(), 0)


class RedirectTests(DmsTestCase):
    def test_unknown_paths_go_to_the_dms_keeping_path_and_query(self):
        for path in ["/", "/dms/r/123e4567/o2/P000012346", "/public/other", "/identityprovider/login?redirect=%2Fdms"]:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 302, path)
            self.assertEqual(response["Location"], "https://dms.example.org" + path)
        self.assertEqual(self.fake.requests, [])

    def test_cannot_be_abused_as_open_redirect(self):
        for path in ["//evil.example/x", "/\\evil.example", "/%2F%2Fevil.example"]:
            location = self.client.get(path)["Location"]
            self.assertTrue(location.startswith("https://dms.example.org/"), location)

    def test_non_get_keeps_method(self):
        self.assertEqual(self.client.post("/dms/x")["Location"], "https://dms.example.org/dms/x")
        self.assertEqual(self.client.post("/dms/x").status_code, 307)

    @override_settings(REDIRECT_PERMANENT=True)
    def test_permanent_redirect(self):
        self.assertEqual(self.client.get("/x").status_code, 301)

    def test_unknown_host_is_rejected(self):
        self.assertEqual(self.client.get("/x", HTTP_HOST="evil.example").status_code, 400)


STATUS_PW = "correct-horse-battery-staple"


@override_settings(STATUS_PASSWORD=STATUS_PW, TRUSTED_PROXY_COUNT=1)
class StatusTests(DmsTestCase):
    def get_status(self, password=None, *, ip="198.51.100.5", proto="https"):
        extra = {"HTTP_X_FORWARDED_FOR": ip}
        if proto:
            extra["HTTP_X_FORWARDED_PROTO"] = proto
        if password is not None:
            extra["HTTP_AUTHORIZATION"] = basic(password)
        return self.client.get("/public/status/", **extra)

    @override_settings(STATUS_PASSWORD="")
    def test_disabled_without_password(self):
        self.assertEqual(self.get_status().status_code, 404)

    def test_requires_password(self):
        challenge = self.get_status()
        self.assertEqual(challenge.status_code, 401)
        self.assertIn("Basic", challenge["WWW-Authenticate"])
        self.assertEqual(self.get_status("wrong").status_code, 401)
        self.assertEqual(
            self.client.get(
                "/public/status/",
                HTTP_AUTHORIZATION="Basic !!!",
                HTTP_X_FORWARDED_FOR="198.51.100.5",
                HTTP_X_FORWARDED_PROTO="https",
            ).status_code,
            401,
        )
        self.assertEqual(self.get_status(STATUS_PW).status_code, 200)

    def test_plain_http_is_refused_without_asking_for_a_password(self):
        for proto in (None, "http"):
            response = self.get_status(proto=proto)
            self.assertEqual(response.status_code, 403)
            self.assertNotIn("WWW-Authenticate", response)
            self.assertEqual(self.get_status(STATUS_PW, proto=proto).status_code, 403)

    @override_settings(TRUSTED_PROXY_COUNT=0)
    def test_forwarded_proto_is_ignored_without_trusted_proxy(self):
        self.assertEqual(self.get_status(STATUS_PW).status_code, 403)

    @override_settings(TRUSTED_PROXY_COUNT=1, STATUS_ALLOW_HTTP=True)
    def test_http_can_be_allowed_for_testing(self):
        self.assertEqual(self.get_status(STATUS_PW, proto=None).status_code, 200)

    def test_client_cannot_guess_forever_from_one_address(self):
        for _ in range(11):
            self.assertEqual(self.get_status("wrong").status_code, 401)
        self.assertEqual(self.get_status(STATUS_PW).status_code, 429)
        self.assertEqual(self.get_status(STATUS_PW, ip="198.51.100.77").status_code, 200)

    def test_distributed_guessing_locks_the_page(self):
        for i in range(31):
            self.assertEqual(self.get_status("wrong", ip=f"203.0.113.{i}").status_code, 401)
        self.assertEqual(self.get_status(STATUS_PW, ip="198.51.100.77").status_code, 429)

    def test_statistics(self):
        now = timezone.now()
        for doc, outcome, age in [
            (DOC, "ok", 0),
            (DOC, "ok", 0),
            ("P000012346", "ok", 0),
            (DOC, "ok", 3),
            (DOC, "upstream_error", 0),
            (DOC, "not_found", 0),
        ]:
            row = DownloadLog.objects.create(document_id=doc, outcome=outcome)
            DownloadLog.objects.filter(pk=row.pk).update(timestamp=now - timedelta(days=age, seconds=1))
        from publicdocs.logbook import compute_statistics

        stats = compute_statistics()
        self.assertEqual(stats["today"], 3)
        self.assertEqual(stats["last_24h"], {"total": 5, "delivered": 3, "unavailable": 1, "errors": 1})
        self.assertEqual(stats["success_rate_24h"], 60.0)
        self.assertEqual(stats["top_documents"][0], {"document_id": DOC, "count": 3})
        self.assertEqual(stats["delivered_in_window"], 4)
        response = self.get_status(STATUS_PW)
        self.assertContains(response, DOC)
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_link_check_figure_only_appears_while_the_link_tool_is_enabled(self):
        self.assertNotContains(self.get_status(STATUS_PW), "Link checks")
        with override_settings(LINK_TOOL_ACCESS="public"):
            self.assertContains(self.get_status(STATUS_PW), "Link checks (24 h)")
        with override_settings(LINK_TOOL_ACCESS="internal"):
            self.assertContains(self.get_status(STATUS_PW), "Link checks (24 h)")

    @override_settings(
        STATUS_ALLOWED_NETWORKS=[ipaddress.ip_network("203.0.113.0/24"), ipaddress.ip_network("2001:db8::/32")]
    )
    def test_only_allowed_networks_reach_the_status_page(self):
        self.assertEqual(self.get_status(STATUS_PW, ip="203.0.113.7").status_code, 200)
        self.assertEqual(self.get_status(STATUS_PW, ip="2001:db8::5").status_code, 200)
        for ip in ("198.51.100.5", "203.0.114.1", "2001:db9::1"):
            denied = self.get_status(STATUS_PW, ip=ip)
            self.assertEqual(denied.status_code, 404, ip)
            self.assertNotIn("WWW-Authenticate", denied)

    @override_settings(STATUS_ALLOWED_NETWORKS=[ipaddress.ip_network("203.0.113.0/24")])
    def test_outsiders_cannot_lock_the_page_for_allowed_clients(self):
        for i in range(60):
            self.get_status("wrong", ip=f"198.51.100.{i}")
        self.assertEqual(self.get_status(STATUS_PW, ip="203.0.113.7").status_code, 200)

    @override_settings(STATUS_ALLOWED_NETWORKS=[ipaddress.ip_network("203.0.113.0/24")])
    def test_restriction_covers_only_the_status_page(self):
        self.assertEqual(self.client.get("/public/health", REMOTE_ADDR="198.51.100.5").status_code, 200)
        self.assertEqual(
            self.client.get("/public/download", {"Q4": "bad"}, REMOTE_ADDR="198.51.100.5").status_code, 400
        )

    def test_empty_database(self):
        self.assertEqual(self.get_status(STATUS_PW).status_code, 200)


@override_settings(LINK_TOOL_ACCESS="public")
class LinkToolTests(DmsTestCase):
    """The link form /public/link: builds the public link and checks availability."""

    def get_link(self, query=None, **extra):
        return self.client.get("/public/link", query or {}, **extra)

    def test_form_is_shown_without_contacting_the_dms(self):
        response = self.get_link()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Dokument-Link")
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertIn("form-action 'self'", response["Content-Security-Policy"])
        self.assertEqual(self.fake.requests, [])
        self.assertEqual(DownloadLog.objects.count(), 0)

    def test_trailing_slash_variant(self):
        self.assertEqual(self.get_link().status_code, 200)
        self.assertEqual(self.client.get("/public/link/").status_code, 200)

    def test_invalid_ids_are_rejected_without_contacting_the_dms(self):
        for query in ({"doc": ""}, {"doc": "junk"}, {"doc": DOC + " x"}, {"doc": [DOC, "P000000002"]}):
            response = self.get_link(query)
            self.assertEqual(response.status_code, 200, query)
            self.assertContains(response, "Ungültige Dokumenten-ID", msg_prefix=str(query))
        self.assertEqual(self.fake.requests, [], "DMS must not be contacted for invalid input")
        self.assertEqual(DownloadLog.objects.count(), 0)

    def test_available_document_with_the_legacy_url(self):
        self.fake.add_pdf(DOC, filename="Organigramm-P.PDF")
        response = self.get_link({"doc": DOC})
        self.assertContains(response, "Dokument ist öffentlich verfügbar")
        self.assertContains(response, "Organigramm-P.PDF")
        self.assertContains(response, "application/pdf")
        self.assertContains(response, f"http://testserver/public/download?Q4={DOC}")
        self.assertEqual(len(self.fake.document_requests()), 1)
        row = DownloadLog.objects.get()
        self.assertEqual((row.document_id, row.outcome, row.origin), (DOC, "ok", "check"))
        self.assertEqual(row.size_bytes, len(PDF))

    def test_checks_are_logged_but_do_not_distort_the_download_statistics(self):
        self.fake.add_pdf(DOC)
        self.get_link({"doc": DOC})
        from publicdocs.logbook import compute_statistics

        stats = compute_statistics()
        self.assertEqual(stats["today"], 0)
        self.assertEqual(stats["delivered_in_window"], 0)
        self.assertEqual(stats["checks_last_24h"], 1)
        self.assertEqual(stats["top_documents"], [])
        self.assertEqual(stats["last_ok"], None)

    def test_link_has_a_copy_button_and_only_self_hosted_script(self):
        self.fake.add_pdf(DOC)
        response = self.get_link({"doc": DOC})
        self.assertContains(response, 'data-copy-target="link"')
        self.assertContains(response, "/public/static/publicdocs/link.js")
        self.assertIn("script-src 'self'", response["Content-Security-Policy"])
        html = response.content.decode()
        self.assertNotIn("Blob", html)  # internal detail; staff needs title, size and type only

    @override_settings(READABLE_DOWNLOAD_URLS=True)
    def test_available_document_with_the_readable_url(self):
        self.fake.add_pdf(DOC)
        response = self.get_link({"doc": DOC})
        self.assertContains(response, f"http://testserver/public/download/{DOC}")

    @override_settings(READABLE_DOWNLOAD_URLS=True, TRUSTED_PROXY_COUNT=1)
    def test_link_uses_https_as_reported_by_the_trusted_proxy(self):
        response = self.get_link({"doc": DOC}, HTTP_X_FORWARDED_PROTO="https")
        self.assertContains(response, f"https://testserver/public/download/{DOC}")

    def test_unavailable_document(self):
        response = self.get_link({"doc": "P000000001"})
        self.assertContains(response, "Dokument ist derzeit nicht öffentlich verfügbar")
        self.assertContains(response, "http://testserver/public/download?Q4=P000000001")
        row = DownloadLog.objects.get()
        self.assertEqual((row.outcome, row.origin), ("not_found", "check"))

    def test_allowlist_is_respected_without_contacting_the_dms(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "allow.txt")
            path.write_text("P000012346\n")
            with override_settings(DOCUMENT_ALLOWLIST_FILE=str(path)):
                response = self.get_link({"doc": DOC})
                self.assertContains(response, "Dokument ist derzeit nicht öffentlich verfügbar")
                self.assertEqual(self.fake.requests, [])

    def test_dms_error_is_reported_as_temporarily_unavailable(self):
        self.fake.add_status(DOC, "main", 500)
        response = self.get_link({"doc": DOC})
        self.assertContains(response, "vorübergehend nicht erreichbar")
        row = DownloadLog.objects.get()
        self.assertEqual((row.outcome, row.origin), ("upstream_error", "check"))

    @override_settings(RATE_LIMIT_PER_IP="2/d")
    def test_checks_share_the_download_budget(self):
        self.fake.add_pdf(DOC)
        self.get_link({"doc": DOC})
        self.get_link({"doc": DOC})
        self.assertEqual(self.get_link({"doc": DOC}).status_code, 429)
        self.assertEqual(self.client.get(URL, {"Q4": DOC}).status_code, 429)

    @override_settings(RATE_LIMIT_PER_IP="1/d", RATE_LIMIT_GLOBAL="1000/d")
    def test_checks_count_toward_the_global_limit_only_when_valid(self):
        self.fake.add_pdf(DOC)
        for _ in range(5):
            self.get_link({"doc": "junk"}, REMOTE_ADDR="198.51.100.1")
        self.get_link({"doc": DOC}, REMOTE_ADDR="198.51.100.2")

    @override_settings(MAX_CONCURRENT_PER_IP=1)
    def test_check_releases_its_slot(self):
        self.fake.add_pdf(DOC)
        self.get_link({"doc": DOC})
        response = self.client.get(URL, {"Q4": DOC}, REMOTE_ADDR="127.0.0.1")
        self.assertEqual(response.status_code, 200)
        self.get_body(response)

    def test_only_get_is_allowed(self):
        response = self.client.post("/public/link", {"doc": DOC})
        self.assertEqual(response.status_code, 405)
        self.assertEqual(response["Allow"], "GET")
        self.assertEqual(self.fake.requests, [])


class LinkToolAccessTests(DmsTestCase):
    def test_disabled_by_default(self):
        for query in (None, {"doc": DOC}):
            response = self.client.get("/public/link", query or {})
            self.assertEqual(response.status_code, 404, query)
        self.assertEqual(self.fake.requests, [])

    @override_settings(LINK_TOOL_ACCESS="public")
    def test_public_mode_answers_the_form(self):
        self.assertEqual(self.client.get("/public/link").status_code, 200)

    @override_settings(
        LINK_TOOL_ACCESS="internal",
        LINK_ALLOWED_NETWORKS=[ipaddress.ip_network("203.0.113.0/24")],
        TRUSTED_PROXY_COUNT=1,
    )
    def test_internal_mode_only_allows_listed_networks(self):
        self.fake.add_pdf(DOC)
        allowed = self.client.get("/public/link", {"doc": DOC}, HTTP_X_FORWARDED_FOR="203.0.113.7")
        self.assertEqual(allowed.status_code, 200)
        self.assertContains(allowed, "Dokument ist öffentlich verfügbar")
        for ip in ("198.51.100.5", "203.0.114.1"):
            denied = self.client.get("/public/link", {"doc": DOC}, HTTP_X_FORWARDED_FOR=ip)
            self.assertEqual(denied.status_code, 404, ip)
        # outsiders never reach the DMS or any counter
        self.assertEqual(len(self.fake.document_requests()), 1)

    @override_settings(
        LINK_TOOL_ACCESS="internal",
        LINK_ALLOWED_NETWORKS=[ipaddress.ip_network("203.0.113.0/24")],
        TRUSTED_PROXY_COUNT=1,
    )
    def test_internal_mode_covers_only_the_link_tool(self):
        self.assertEqual(self.client.get("/public/download", {"Q4": "bad"}).status_code, 400)


class TrailingSlashTests(DmsTestCase):
    @override_settings(STATUS_PASSWORD="correct-horse-battery-staple", STATUS_ALLOW_HTTP=True)
    def test_pages_answer_with_and_without_trailing_slash(self):
        auth = {"HTTP_AUTHORIZATION": basic("correct-horse-battery-staple")}
        for path in ("/public/status", "/public/status/"):
            self.assertEqual(self.client.get(path, **auth).status_code, 200, path)
            self.assertEqual(self.client.get(path).status_code, 401, path)
        for path in ("/public/health", "/public/health/"):
            self.assertEqual(self.client.get(path).json(), {"status": "ok"}, path)
        for path in ("/public/download", "/public/download/"):
            self.assertEqual(self.client.get(path, {"Q4": "bad"}).status_code, 400, path)

    def test_other_paths_below_public_are_still_redirected(self):
        for path in ("/public/statusx", "/public/status//", "/public/health/x"):
            self.assertEqual(self.client.get(path).status_code, 302, path)


class LanguageMarkupTests(DmsTestCase):
    def test_error_pages_are_german_with_marked_english_section(self):
        html = self.client.get("/public/download", {"Q4": "bad"}).content.decode()
        self.assertIn('<html lang="de">', html)
        self.assertIn('<div lang="en">', html)
        self.assertIn("Invalid request", html.split('<div lang="en">')[1])
        self.assertNotIn("Invalid request", html.split('<div lang="en">')[0])

    @override_settings(STATUS_PASSWORD="correct-horse-battery-staple", STATUS_ALLOW_HTTP=True)
    def test_status_page_is_marked_english_but_footer_stays_german(self):
        html = self.client.get(
            "/public/status", HTTP_AUTHORIZATION=basic("correct-horse-battery-staple")
        ).content.decode()
        self.assertIn('<html lang="en">', html)
        self.assertIn('<footer class="border-top bg-white py-3 small text-body-secondary" lang="de">', html)
        self.assertIn('<span lang="en">Powered by', html)


class BrandingLanguageMarkupTests(DmsTestCase):
    @override_settings(BRANDING_LANGUAGE="fr")
    def test_configured_texts_carry_the_branding_language(self):
        html = self.client.get("/public/download", {"Q4": "bad"}).content.decode()
        self.assertIn('lang="fr">', html.split("<footer")[1][:200])
        self.assertIn('app-title" lang="fr">', html)
        self.assertIn('<html lang="de">', html)  # built-in texts stay German/English


class AssetCachingTests(DmsTestCase):
    def page_asset_urls(self):
        html = self.client.get("/public/download", {"Q4": "bad"}).content.decode()
        import re

        return {
            name: m.group(1).replace("&amp;", "&")
            for name in ("theme.css", "logo")
            if (m := re.search(rf'(?:href|src)="(/public/{re.escape(name)}\?v=[^"]+)"', html))
        }

    def test_versioned_urls_are_cached_for_a_year_others_only_briefly(self):
        with tempfile.TemporaryDirectory() as tmp:
            logo = Path(tmp, "logo.png")
            logo.write_bytes(b"\x89PNG fake")
            with override_settings(LOGO_PATH=str(logo)):
                urls = self.page_asset_urls()
                self.assertEqual(set(urls), {"theme.css", "logo"})
                for url in urls.values():
                    self.assertEqual(self.client.get(url)["Cache-Control"], "public, max-age=31536000, immutable", url)
                    plain = url.split("?")[0]
                    self.assertEqual(self.client.get(plain)["Cache-Control"], "public, max-age=300")
                    self.assertEqual(self.client.get(plain + "?v=wrong")["Cache-Control"], "public, max-age=300")

    def test_changing_colour_or_logo_changes_the_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            logo = Path(tmp, "logo.png")
            logo.write_bytes(b"\x89PNG one")
            with override_settings(LOGO_PATH=str(logo)):
                before = self.page_asset_urls()
                logo.write_bytes(b"\x89PNG a different, longer logo")  # replaced on the fly, no restart
                self.assertNotEqual(self.page_asset_urls()["logo"], before["logo"])
                self.assertEqual(self.page_asset_urls()["theme.css"], before["theme.css"])
                with override_settings(PRIMARY_COLOR="#00a550"):
                    self.assertNotEqual(self.page_asset_urls()["theme.css"], before["theme.css"])

    def test_theme_is_rendered_once_per_colour(self):
        from publicdocs import theme

        theme.theme_css.cache_clear()
        for _ in range(3):
            self.client.get("/public/theme.css")
        self.assertEqual(theme.theme_css.cache_info().misses, 1)

    def test_unusable_logos_are_not_linked(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, content in (("logo.exe", b"x"), ("big.png", b"x" * (2 * 1024 * 1024 + 1))):
                Path(tmp, name).write_bytes(content)
                with override_settings(LOGO_PATH=str(Path(tmp, name))):
                    self.assertNotIn("logo", self.page_asset_urls())
                    self.assertEqual(self.client.get("/public/logo").status_code, 404)
            with override_settings(LOGO_PATH=tmp + "/logo.png"):  # missing file
                self.assertNotIn("logo", self.page_asset_urls())


class MiscViewTests(DmsTestCase):
    def test_health(self):
        response = self.client.get("/public/health")
        self.assertEqual(response.json(), {"status": "ok"})
        self.assertEqual(self.fake.requests, [], "health must not depend on the DMS")

    @override_settings(
        SITE_NAME="Portal X",
        INSTITUTION_NAME="Institution Y",
        IMPRINT_URL="https://example.org/imprint",
        IMPRINT_LABEL="Legal notice",
        PRIVACY_URL="",
    )
    def test_names_and_footer_links_are_configurable(self):
        html = self.client.get("/public/download", {"Q4": "bad"}).content.decode()
        self.assertIn("Ungültige Anfrage | Portal X</title>", html)
        self.assertIn("Institution Y", html)
        self.assertIn('<a href="https://example.org/imprint">Legal notice</a>', html)
        self.assertNotIn("Datenschutz", html)

    def test_footer_links_to_the_source_repository(self):
        html = self.client.get("/public/download", {"Q4": "bad"}).content.decode()
        self.assertIn('href="https://github.com/scinnod/dvelop-public-documents"', html)
        with override_settings(SOURCE_URL=""):
            self.assertNotIn(
                "dvelop-public-documents", self.client.get("/public/download", {"Q4": "bad"}).content.decode()
            )

    def test_theme_uses_configured_color_with_readable_text(self):
        with override_settings(PRIMARY_COLOR="#00a550"):
            css = self.client.get("/public/theme.css").content.decode()
        self.assertIn("--bs-primary: #00a550;", css)
        with override_settings(PRIMARY_COLOR="#ffd800"):
            self.assertIn("--bs-btn-color: #000000;", self.client.get("/public/theme.css").content.decode())

    def test_logo_absent_then_present(self):
        with override_settings(LOGO_PATH="/nonexistent/logo.png"):
            self.assertEqual(self.client.get("/public/logo").status_code, 404)
            self.assertNotContains(self.client.get("/public/status/"), "<img", status_code=404)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "logo.svg")
            path.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
            with override_settings(LOGO_PATH=str(path)):
                response = self.client.get("/public/logo")
                self.assertEqual(response["Content-Type"], "image/svg+xml")
                self.assertIn("sandbox", response["Content-Security-Policy"])
                self.assertContains(self.client.get("/public/status/"), 'src="/public/logo?v=', status_code=404)

    def test_pages_carry_security_headers_and_local_assets_only(self):
        response = self.client.get("/public/status/")
        self.assertIn("default-src 'none'", response["Content-Security-Policy"])
        self.assertEqual(response["X-Frame-Options"], "DENY")
        html = response.content.decode()
        self.assertIn("/public/static/publicdocs/vendor/bootstrap/bootstrap.min.css", html)
        self.assertNotIn("cdn", html.lower())
