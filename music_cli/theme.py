"""Colours for the screen: each song gets its own hue, and everything is built from it in OKLCH."""

import hashlib
from dataclasses import dataclass

from .color import hue_of, oklch, oklch_ramp

DEFAULT_HUE = 70  # marigold


@dataclass
class Theme:
    accent: tuple
    text: tuple       # current lyric, title
    near: tuple       # lyric lines next to the current one
    muted: tuple      # secondary text
    faint: tuple      # hints, far lyric lines
    rail: tuple       # unplayed part of the progress bar
    grad: list        # visualizer colours, bottom -> top
    flash: tuple      # beat glow colour
    beat: list        # background colours the screen steps through on beats


def luminance(rgb):
    def ch(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


# bar gradients, bottom -> top, as OKLCH stops; picked so no stretch of them turns olive
PALETTES = {
    "sunset": [(0.60, 0.20, 355), (0.72, 0.17, 35), (0.88, 0.10, 75)],
    "lagoon": [(0.58, 0.14, 255), (0.72, 0.12, 205), (0.90, 0.08, 170)],
    "berry": [(0.55, 0.20, 320), (0.70, 0.17, 350), (0.88, 0.08, 20)],
    "aurora": [(0.55, 0.17, 285), (0.72, 0.13, 230), (0.90, 0.10, 180)],
    "ember": [(0.60, 0.20, 25), (0.75, 0.16, 55), (0.90, 0.12, 90)],
    "lilac": [(0.60, 0.15, 270), (0.74, 0.13, 310), (0.90, 0.07, 350)],
}
# deep jewel tones the screen steps through on beats (no olive)
BEAT_HUES = (5, 165, 205, 240, 275, 315)


def _theme(stops, accent_hue):
    return Theme(
        accent=oklch(0.80, 0.12, accent_hue),
        text=(247, 245, 240),       # warm off-white
        near=(201, 192, 173),
        muted=(174, 166, 156),
        faint=(122, 115, 108),
        rail=(70, 64, 60),
        grad=oklch_ramp(stops, 12),
        flash=oklch(0.80, 0.12, accent_hue),
        beat=[oklch(0.36, 0.11, h) for h in BEAT_HUES],
    )


def theme_for_song(key):
    """Same song, same colours."""
    n = int(hashlib.sha1((key or "").encode("utf-8")).hexdigest(), 16)
    stops = list(PALETTES.values())[n % len(PALETTES)]
    return _theme(stops, stops[1][2])


def theme_for_hue(hue):
    """A gradient around one hue, for a fixed accent colour."""
    h = hue % 360
    if 95 <= h <= 135:          # keep away from olive
        h = 85 if h < 115 else 150
    return _theme([(0.58, 0.16, h - 35), (0.72, 0.14, h), (0.89, 0.08, h + 30)], h)


def default_theme(accent_hex=None):
    if accent_hex:
        return theme_for_hue(accent_hue(accent_hex))
    return _theme(PALETTES["ember"], 55)


def accent_hue(accent_hex):
    try:
        x = accent_hex.lstrip("#")
        return hue_of((int(x[0:2], 16), int(x[2:4], 16), int(x[4:6], 16)))
    except (ValueError, IndexError, AttributeError):
        return DEFAULT_HUE
