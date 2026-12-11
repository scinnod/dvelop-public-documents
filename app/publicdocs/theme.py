"""Theme colours derived from PRIMARY_COLOR, and the mounted logo file: both come with a version for cache busting."""

import functools
import hashlib
import stat
from pathlib import Path

from django.conf import settings
from django.template.loader import render_to_string

LOGO_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}
LOGO_MAX_BYTES = 2 * 1024 * 1024


def _to_rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def _to_hex(rgb) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, round(c))) for c in rgb))


def _mix(color: str, other: tuple[int, int, int], weight: float) -> str:
    """Return ``color`` mixed with ``other``; ``weight`` is the share of ``other``."""
    return _to_hex(tuple(c * (1 - weight) + o * weight for c, o in zip(_to_rgb(color), other, strict=True)))


def _luminance(color: str) -> float:
    def channel(value: int) -> float:
        v = value / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in _to_rgb(color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_text(color: str) -> str:
    """Black or white, whichever has the better contrast on ``color`` (WCAG)."""
    lum = _luminance(color)
    return "#000000" if (lum + 0.05) / 0.05 > 1.05 / (lum + 0.05) else "#ffffff"


def palette(primary: str) -> dict[str, str]:
    primary = primary.lower()
    white, black = (255, 255, 255), (0, 0, 0)
    return {
        "primary": primary,
        "primary_rgb": ", ".join(str(c) for c in _to_rgb(primary)),
        "on_primary": contrast_text(primary),
        "hover": _mix(primary, black, 0.15) if contrast_text(primary) == "#ffffff" else _mix(primary, white, 0.15),
        "active": _mix(primary, black, 0.2) if contrast_text(primary) == "#ffffff" else _mix(primary, white, 0.2),
        "subtle_bg": _mix(primary, white, 0.8),
        "subtle_border": _mix(primary, white, 0.6),
        "emphasis": _mix(primary, black, 0.6),
        "link": primary if _luminance(primary) < 0.35 else _mix(primary, black, 0.4),
        "link_hover": _mix(primary, black, 0.25),
    }


@functools.cache
def theme_css(color: str) -> tuple[str, str]:
    """(css, version) for a primary colour. The colour only changes with the environment, so this renders once."""
    css = render_to_string("publicdocs/theme.css", palette(color))
    return css, hashlib.sha256(css.encode()).hexdigest()[:12]


def logo_file() -> tuple[Path, str, str] | None:
    """(path, content type, version) of the usable logo, else None. One stat() call; the logo may change at any time."""
    path = Path(settings.LOGO_PATH)
    content_type = LOGO_TYPES.get(path.suffix.lower())
    if not content_type:
        return None
    try:
        info = path.stat()
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size > LOGO_MAX_BYTES:
        return None
    return path, content_type, f"{info.st_mtime_ns:x}-{info.st_size:x}"
