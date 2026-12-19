"""Album art: download, draw with half-blocks, and pick a colour theme from it."""

import colorsys
import hashlib
import os
import shutil
import subprocess
import urllib.request
from dataclasses import dataclass

from .config import CACHE, IS_WINDOWS
from .term import mix

try:
    from PIL import Image
except ImportError:  # art is optional
    Image = None

MARIGOLD = (244, 178, 62)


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
    beat: list        # background colours the visualizer steps through on beats


def _hsv(h, s, v):
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, max(0, min(1, s)), max(0, min(1, v)))
    return (int(r * 255), int(g * 255), int(b * 255))


def luminance(rgb):
    def ch(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def theme_from_rgb(rgb):
    h, s, v = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))
    s = min(max(s, 0.45), 0.78)
    accent = _hsv(h, s, 0.97)
    while luminance(accent) < 0.32 and s > 0.2:  # deep blues/purples: lift them
        s -= 0.04
        accent = _hsv(h, s, 1.0)
    warm_white = (246, 243, 236)
    grey = (150, 148, 144)
    return Theme(
        accent=accent,
        text=mix(warm_white, accent, 0.10),
        near=mix((196, 193, 187), accent, 0.12),
        muted=mix(grey, accent, 0.14),
        faint=mix((100, 99, 97), accent, 0.12),
        rail=mix((70, 69, 68), accent, 0.12),
        grad=[_hsv(h, s + 0.12, 0.50), _hsv(h, s + 0.06, 0.70), _hsv(h + 0.02, s - 0.05, 0.88),
              _hsv(h + 0.04, s - 0.25, 1.0), _hsv(h + 0.06, 0.18, 1.0)],
        flash=accent,
        beat=beat_palette(h),
    )


def _at_luminance(h, s, target):
    lo, hi = 0.15, 1.0
    for _ in range(14):
        v = (lo + hi) / 2
        if luminance(_hsv(h, s, v)) < target:
            lo = v
        else:
            hi = v
    return _hsv(h, s, (lo + hi) / 2)


def beat_palette(h):
    """Six background colours from the cover's hue: the hue itself, its opposite and
    neighbours around the wheel, all at the same perceived brightness so no beat
    looks heavier than another, and all dark enough that light bars stay readable."""
    hues = []
    for dh in (0.0, 0.5, 0.17, 0.67, -0.17, 0.33, 0.08, 0.58):
        hh = (h + dh) % 1.0
        if 0.09 <= hh <= 0.24:  # dark yellows turn olive; nudge them to orange or green
            hh = 0.05 if hh < 0.165 else 0.30
        if all(min(abs(hh - x), 1 - abs(hh - x)) > 0.07 for x in hues):
            hues.append(hh)
    return [_at_luminance(hh, 0.78, 0.085) for hh in hues[:6]]


def default_theme(accent_hex=None):
    if accent_hex:
        try:
            x = accent_hex.lstrip("#")
            return theme_from_rgb((int(x[0:2], 16), int(x[2:4], 16), int(x[4:6], 16)))
        except (ValueError, IndexError):
            pass
    return theme_from_rgb(MARIGOLD)


def _cache_file(track):
    return CACHE / "art" / (hashlib.sha1(track.key().encode("utf-8")).hexdigest()[:16] + ".jpg")


def fetch(track):
    """Download (or extract) the cover; returns a file path or None."""
    if Image is None:
        return None
    out = _cache_file(track)
    if out.exists() and out.stat().st_size > 0:
        return str(out)
    tmp = str(out) + ".part"
    try:
        if track.local:
            ff = shutil.which("ffmpeg")
            if not ff:
                return None
            subprocess.run([ff, "-nostdin", "-v", "error", "-y", "-i", track.local, "-an",
                            "-frames:v", "1", "-f", "image2", tmp], capture_output=True, timeout=20,
                           creationflags=0x08000000 if IS_WINDOWS else 0)
        elif track.thumb:
            req = urllib.request.Request(track.thumb, headers={"User-Agent": "music-cli"})
            with urllib.request.urlopen(req, timeout=10) as f, open(tmp, "wb") as o:
                o.write(f.read())
        else:
            return None
        if os.path.exists(tmp) and os.path.getsize(tmp) > 0:
            os.replace(tmp, out)
            return str(out)
    except Exception:
        pass
    try:
        os.remove(tmp)
    except OSError:
        pass
    return None


class Art:
    def __init__(self, path):
        img = Image.open(path).convert("RGB")
        img.thumbnail((320, 320))
        self.img = img
        self.aspect = img.width / img.height
        self._cache = {}
        self.theme = theme_from_rgb(self._dominant())

    def _dominant(self):
        small = self.img.resize((48, 48))
        buckets = {}
        for r, g, b in small.getdata():
            h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
            if v < 0.22 or s < 0.18:
                continue
            k = (int(h * 24) % 24, int(s * 4), int(v * 4))
            w = (s ** 1.5) * v
            e = buckets.setdefault(k, [0.0, 0.0, 0.0, 0.0])
            e[0] += w
            e[1] += r * w
            e[2] += g * w
            e[3] += b * w
        if not buckets:
            return MARIGOLD
        wt, r, g, b = max(buckets.values(), key=lambda e: e[0])
        return (int(r / wt), int(g / wt), int(b / wt))

    def fit(self, max_w, max_h):
        """Size in cells that keeps the picture's shape within max_w x max_h."""
        w = max_w
        h = round(w / self.aspect / 2)
        if h > max_h:
            h = max_h
            w = round(h * 2 * self.aspect)
        return max(1, w), max(1, h)

    def cells(self, w, h):
        """Rows of (top_rgb, bottom_rgb) pairs, drawn as '▀'."""
        key = (w, h)
        if key not in self._cache:
            img = self.img.resize((w, h * 2), Image.LANCZOS)
            px = img.load()
            self._cache = {key: [[(px[x, 2 * y], px[x, 2 * y + 1]) for x in range(w)] for y in range(h)]}
        return self._cache[key]
