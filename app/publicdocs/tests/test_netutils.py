from django.test import RequestFactory, SimpleTestCase, override_settings

from publicdocs.netutils import client_ip, is_https, mask_ip, sanitize_referrer


class ClientIpTests(SimpleTestCase):
    def ip(self, remote="10.0.0.2", xff=None):
        extra = {"REMOTE_ADDR": remote}
        if xff is not None:
            extra["HTTP_X_FORWARDED_FOR"] = xff
        return client_ip(RequestFactory().get("/", **extra))

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_one_proxy_uses_rightmost_entry_and_ignores_spoofed_ones(self):
        self.assertEqual(self.ip(xff="198.51.100.9"), "198.51.100.9")
        self.assertEqual(self.ip(xff="6.6.6.6, 198.51.100.9"), "198.51.100.9")

    @override_settings(TRUSTED_PROXY_COUNT=2)
    def test_two_proxies(self):
        self.assertEqual(self.ip(xff="6.6.6.6, 198.51.100.9, 10.1.1.1"), "198.51.100.9")

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_falls_back_to_peer_without_or_with_garbage_header(self):
        self.assertEqual(self.ip(), "10.0.0.2")
        self.assertEqual(self.ip(xff="not-an-ip"), "10.0.0.2")

    @override_settings(TRUSTED_PROXY_COUNT=0)
    def test_forwarded_header_ignored_without_trusted_proxy(self):
        self.assertEqual(self.ip(xff="198.51.100.9"), "10.0.0.2")

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_ipv4_mapped_ipv6_is_normalised(self):
        self.assertEqual(self.ip(xff="::ffff:198.51.100.9"), "198.51.100.9")


class ClientIpFormatTests(SimpleTestCase):
    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_addresses_with_port_are_understood(self):
        for header, expected in [("198.51.100.9:5678", "198.51.100.9"), ("[2001:db8::1]:443", "2001:db8::1")]:
            request = RequestFactory().get("/", REMOTE_ADDR="10.0.0.2", HTTP_X_FORWARDED_FOR=header)
            self.assertEqual(client_ip(request), expected)


class IsHttpsTests(SimpleTestCase):
    def secure(self, proto, count):
        extra = {} if proto is None else {"HTTP_X_FORWARDED_PROTO": proto}
        with override_settings(TRUSTED_PROXY_COUNT=count):
            return is_https(RequestFactory().get("/", **extra))

    def test_behind_one_proxy(self):
        self.assertTrue(self.secure("https", 1))
        self.assertTrue(self.secure("HTTPS", 1))
        self.assertFalse(self.secure("http", 1))
        self.assertFalse(self.secure(None, 1))

    def test_rightmost_trusted_entry_counts(self):
        self.assertFalse(self.secure("https, http", 1))  # client-supplied "https", proxy saw http
        self.assertTrue(self.secure("http, https", 1))
        self.assertTrue(self.secure("http, https, http", 2))

    def test_header_is_ignored_without_trusted_proxy(self):
        self.assertFalse(self.secure("https", 0))


class MaskIpTests(SimpleTestCase):
    def test_ipv4(self):
        self.assertEqual(mask_ip("198.51.100.77", 24, 48), "198.51.100.0")
        self.assertEqual(mask_ip("198.51.100.77", 16, 48), "198.51.0.0")
        self.assertEqual(mask_ip("198.51.100.77", 32, 48), "198.51.100.77")

    def test_ipv6(self):
        self.assertEqual(mask_ip("2001:db8:abcd:1234::1", 24, 48), "2001:db8:abcd::")

    def test_invalid(self):
        self.assertEqual(mask_ip("garbage", 24, 48), "")


class ReferrerTests(SimpleTestCase):
    URL = "https://user:pw@www.jade-hs.de:8443/studium/seite?token=abc#frag"

    def test_modes(self):
        self.assertEqual(sanitize_referrer(self.URL, "full"), self.URL)
        self.assertEqual(sanitize_referrer(self.URL, "path"), "https://www.jade-hs.de:8443/studium/seite")
        self.assertEqual(sanitize_referrer(self.URL, "origin"), "https://www.jade-hs.de:8443")
        self.assertEqual(sanitize_referrer(self.URL, "none"), "")

    def test_reducing_modes_reject_non_http_and_garbage(self):
        self.assertEqual(sanitize_referrer("javascript:alert(1)", "path"), "")
        self.assertEqual(sanitize_referrer("android-app://com.example", "path"), "")
        self.assertEqual(sanitize_referrer("https://[::1", "path"), "")
        self.assertEqual(sanitize_referrer("", "path"), "")

    def test_full_mode_keeps_everything_but_control_characters(self):
        self.assertEqual(
            sanitize_referrer("android-app://com.example/x?y=1", "full"), "android-app://com.example/x?y=1"
        )
        self.assertEqual(
            sanitize_referrer("https://a.example/\r\nSet-Cookie: x", "full"), "https://a.example/Set-Cookie: x"
        )

    def test_length_is_capped(self):
        for mode in ("full", "path"):
            self.assertEqual(len(sanitize_referrer("https://a.example/" + "x" * 5000, mode)), 2048)
