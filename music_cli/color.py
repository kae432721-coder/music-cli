"""OKLCH colour helpers: even-looking gradients and hue-matched palettes."""

import math


def oklch(L, C, h):
    """OKLCH (lightness 0..1, chroma, hue in degrees) -> sRGB tuple."""
    a, b = C * math.cos(math.radians(h)), C * math.sin(math.radians(h))
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    rgb = (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
           -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
           -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)

    def enc(x):
        x = max(0.0, min(1.0, x))
        x = 12.92 * x if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055
        return int(round(max(0.0, min(1.0, x)) * 255))

    return tuple(enc(x) for x in rgb)


def oklch_ramp(stops, n):
    """n colours along OKLCH stops [(L, C, h), ...]. Between two stops the hue takes the
    short way round the colour wheel (355 to 35 goes through red, not through green)."""
    out = []
    for i in range(n):
        f = i / max(1, n - 1) * (len(stops) - 1)
        k = min(int(f), len(stops) - 2)
        t = f - k
        (L1, C1, h1), (L2, C2, h2) = stops[k], stops[k + 1]
        dh = (h2 - h1 + 180) % 360 - 180
        out.append(oklch(L1 + (L2 - L1) * t, C1 + (C2 - C1) * t, h1 + dh * t))
    return out


def hue_of(rgb):
    """OKLCH hue (degrees) of an sRGB colour."""
    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in rgb)
    l = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    a = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s
    bb = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s
    return math.degrees(math.atan2(bb, a)) % 360
