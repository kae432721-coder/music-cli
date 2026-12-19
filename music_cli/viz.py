"""Draws the visualizer: gradient bars or a smooth braille wave."""

import math
import random
import time

from .analyzer import BANDS, np
from .term import mix

BLOCKS = " ▁▂▃▄▅▆▇█"
STYLES = ("bars", "wave", "off")
# braille dot bits for (row 0..3, column 0..1)
_DOTS = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))


def gradient(stops, f):
    f = max(0.0, min(1.0, f)) * (len(stops) - 1)
    i = min(int(f), len(stops) - 2)
    return mix(stops[i], stops[i + 1], f - i)


class Visualizer:
    def __init__(self):
        self.vals = None
        self.at = time.monotonic()

    def reset(self):
        self.vals = None

    def step(self, levels, n):
        """Resample band levels to n values and smooth them over time."""
        now = time.monotonic()
        dt = min(0.1, now - self.at)
        self.at = now
        if np is None:
            return [0.0] * n
        if levels is None:
            target = np.zeros(n, dtype=np.float32)
        else:
            pos = np.linspace(0, BANDS - 1, n)
            target = np.interp(pos, np.arange(BANDS), levels).astype(np.float32)
        prev = self.vals
        if prev is None or len(prev) != n:
            prev = np.zeros(n, dtype=np.float32)
        rise = prev + (target - prev) * min(1.0, dt * 28)
        fall = np.maximum(target, prev - dt * 1.6)
        self.vals = np.where(target > prev, rise, fall)
        return self.vals

    # -- styles
    def draw_bars(self, cv, x, y, w, h, levels, theme, bg, lift=0.0):
        if w < 4 or h < 1:
            return
        bar, gap = (2, 1) if w >= 40 else (1, 0)
        n = max(1, (w + gap) // (bar + gap))
        vals = self.step(levels, n)
        total = n * bar + (n - 1) * gap
        x0 = x + (w - total) // 2
        quiet = levels is None
        lighten = lift_for(theme.grad, bg) if bg else 0.0
        for r in range(h):
            yy = y + h - 1 - r
            col = gradient(theme.grad, (r + 0.5) / h)
            if lighten:
                col = mix(col, (255, 255, 255), lighten)
            if lift:
                col = mix(col, (255, 255, 255), lift)
            if quiet and r == 0:
                cv.put(x, yy, "▁" * w, (theme.rail, bg, 0))
                continue
            parts = []
            for v in vals:
                c = int(v * h * 8 - r * 8)
                c = 0 if c < 0 else 8 if c > 8 else c
                parts.append(BLOCKS[c] * bar)
            line = (" " * gap).join(parts)
            if bg:
                cv.put(x, yy, " " * w, (None, bg, 0))
            cv.put(x0, yy, line, (col, bg, 0))

    def draw_wave(self, cv, x, y, w, h, levels, theme, bg, lift=0.0):
        if w < 4 or h < 1:
            return
        n = w * 2
        vals = self.step(levels, max(8, n // 2))
        if np is not None:
            xs = np.linspace(0, len(vals) - 1, n)
            pts = np.interp(xs, np.arange(len(vals)), vals)
            k = np.array([1, 3, 5, 3, 1], dtype=np.float32)
            pts = np.convolve(np.pad(pts, 2, mode="edge"), k / k.sum(), mode="valid")
        else:
            pts = [0.0] * n
        rows = h * 4
        thick = 2 if h >= 6 else 1
        grid = [[0] * w for _ in range(h)]
        prev = None
        for i in range(n):
            yv = int(round((1.0 - float(pts[i])) * (rows - 1 - thick)))
            lo, hi = (yv, yv) if prev is None else (min(prev, yv), max(prev, yv))
            for yy in range(lo, hi + thick):
                if 0 <= yy < rows:
                    grid[yy >> 2][i >> 1] |= _DOTS[yy & 3][i & 1]
            prev = yv
        lighten = lift_for(theme.grad, bg) if bg else 0.0
        for r in range(h):
            col = gradient(theme.grad, 1.0 - (r + 0.5) / h)
            if lighten:
                col = mix(col, (255, 255, 255), lighten)
            if lift:
                col = mix(col, (255, 255, 255), lift)
            line = "".join(chr(0x2800 + b) if b else " " for b in grid[r])
            cv.put(x, y + r, line, (col, bg, 0))


def _lum(rgb):
    def ch(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(rgb[0]) + 0.7152 * ch(rgb[1]) + 0.0722 * ch(rgb[2])


def readable(col, bg, ratio=3.0):
    """Lighten a bar colour until it stands out against a coloured background."""
    lb = _lum(bg)
    for _ in range(10):
        if (_lum(col) + 0.05) / (lb + 0.05) >= ratio:
            break
        col = mix(col, (255, 255, 255), 0.18)
    return col


def lift_for(grad, bg, ratio=2.0):
    """How much white to mix into the whole gradient so every part of it stands out
    against bg. One amount for all rows keeps the gradient smooth."""
    lb = _lum(bg)
    t = 0.0
    while t < 0.9:
        if all((_lum(mix(c, (255, 255, 255), t)) + 0.05) / (lb + 0.05) >= ratio for c in grad):
            return t
        t += 0.05
    return t


def tint(bg, height):
    """Bar colour over a coloured background: a light tint of that colour,
    deeper at the bottom and nearly white at the top, so bars stay readable."""
    return readable(mix(bg, (255, 255, 255), 0.42 + 0.48 * height), bg, 2.4)


BEAT_STYLES = ("cycle", "glow", "off")


class BeatFX:
    """What the visualizer's background does on each beat.

    cycle: jump to the next colour of the cover's palette on every beat, with a
           short bright hit, and settle back to the terminal's background when the
           music goes quiet (intros, breakdowns). Like the original cava effect,
           but in colours that belong to the song.
    glow:  a softer tint of the accent colour that fades after each beat.
    """

    QUIET = 1.6   # seconds without a beat before the colour fades away
    FADE = 0.7

    def __init__(self):
        self.beat = None
        self.i = -1
        self.rng = random.Random()

    def reset(self):
        self.beat = None

    def frame(self, style, theme, beat_t, strength, t, term_bg):
        """Returns (background colour or None, how much to brighten the bars)."""
        if style == "off" or beat_t is None:
            return None, 0.0
        since = t - beat_t
        if since < 0:
            return None, 0.0
        hit = math.exp(-since / 0.11) * strength
        if style == "glow":
            k = math.exp(-since / 0.2)
            if not term_bg:
                return None, 0.35 * k
            return (mix(term_bg, theme.flash, 0.45 * k) if k > 0.05 else None), 0.15 * k
        if beat_t != self.beat:
            self.beat = beat_t
            n = len(theme.beat)
            self.i = 0 if self.i < 0 else (self.i + self.rng.randrange(1, n)) % n
        base = theme.beat[self.i % len(theme.beat)]
        col = mix(base, mix(base, (255, 255, 255), 0.30), hit)
        if since > self.QUIET:
            f = min(1.0, (since - self.QUIET) / self.FADE)
            if f >= 1.0:
                return None, 0.0
            col = mix(col, term_bg or (0, 0, 0), f)
        return col, 0.10 * hit
