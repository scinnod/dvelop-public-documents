"""Derive a Bootstrap-compatible colour set from the single configured primary colour."""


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
