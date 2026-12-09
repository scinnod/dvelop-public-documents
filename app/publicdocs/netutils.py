"""Client address handling, IP masking and referrer sanitising."""

import ipaddress
import re
from urllib.parse import urlsplit

from django.conf import settings

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
REFERRER_MAX_LENGTH = 2048


def _parse_ip(value: str):
    value = value.strip()
    # Some proxies append the port: "1.2.3.4:5678" or "[2001:db8::1]:5678".
    if value.startswith("["):
        value = value[1:].partition("]")[0]
    elif value.count(":") == 1:
        value = value.partition(":")[0]
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return None
    return ip.ipv4_mapped if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped else ip


def is_https(request) -> bool:
    """
    Was the client connection HTTPS?

    Behind trusted proxies the n-th entry from the right of X-Forwarded-Proto is used (same
    rule as for X-Forwarded-For); a missing header counts as plain HTTP. Without trusted
    proxies only a TLS connection to this server itself counts, which the container never has.
    """
    count = settings.TRUSTED_PROXY_COUNT
    if count == 0:
        return request.is_secure()
    entries = [e.strip().lower() for e in request.META.get("HTTP_X_FORWARDED_PROTO", "").split(",") if e.strip()]
    return len(entries) >= count and entries[-count] == "https"


def client_ip(request) -> str:
    """
    Return the client address as seen by the outermost trusted proxy.

    With TRUSTED_PROXY_COUNT=n the n-th entry from the right of X-Forwarded-For
    is used: every trusted proxy appends the address it received the request
    from, so entries further left are client-controlled and never trusted.
    Falls back to the TCP peer address.
    """
    count = settings.TRUSTED_PROXY_COUNT
    if count > 0:
        entries = [e for e in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if e.strip()]
        if len(entries) >= count:
            ip = _parse_ip(entries[-count])
            if ip:
                return str(ip)
    ip = _parse_ip(request.META.get("REMOTE_ADDR", ""))
    return str(ip) if ip else "127.0.0.1"


def mask_ip(value: str, ipv4_prefix: int, ipv6_prefix: int) -> str:
    """Keep only the leading ``prefix`` bits of an address (host bits set to zero)."""
    ip = _parse_ip(value)
    if ip is None:
        return ""
    prefix = ipv4_prefix if ip.version == 4 else ipv6_prefix
    return str(ipaddress.ip_network(f"{ip}/{prefix}", strict=False).network_address)


def sanitize_referrer(value: str, mode: str) -> str:
    """
    Prepare a Referer header for storage according to LOG_REFERRER.

    "full" keeps the header as sent (only control characters are removed and the
    length is capped); "origin" and "path" reduce it; "none" stores nothing.
    """
    if mode == "none" or not value:
        return ""
    value = _CONTROL_CHARS.sub("", value.strip())
    if mode == "full":
        return value[:REFERRER_MAX_LENGTH]
    try:
        parts = urlsplit(value)
        host, port = parts.hostname, parts.port
    except ValueError:
        return ""
    if parts.scheme not in {"http", "https"} or not host:
        return ""
    netloc = f"[{host}]" if ":" in host else host
    if port:
        netloc = f"{netloc}:{port}"
    result = f"{parts.scheme}://{netloc}"
    if mode == "path":
        result += parts.path
    return result[:REFERRER_MAX_LENGTH]
