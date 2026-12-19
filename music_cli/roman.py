"""Casual Roman letters for Hindi (Devanagari) and Punjabi (Gurmukhi) lyrics.

Aims for how people type songs ("puri raat chaandni", "tainu", "pyaar"),
not scholarly transliteration. Includes schwa deletion so words read right.
"""

import re

INHERENT = None

_DEVA = {
    "cons": dict(zip(map(chr, range(0x915, 0x93A)), [
        "k", "kh", "g", "gh", "n", "ch", "chh", "j", "jh", "n", "t", "th", "d", "dh", "n",
        "t", "th", "d", "dh", "n", "n", "p", "ph", "b", "bh", "m", "y", "r", "r", "l", "l", "l",
        "v", "sh", "sh", "s", "h"])),
    "pre_nukta": dict(zip(map(chr, range(0x958, 0x960)), ["q", "kh", "gh", "z", "r", "rh", "f", "y"])),
    "nukta": {"\u0915": "q", "\u0916": "kh", "\u0917": "gh", "\u091c": "z", "\u0921": "r",
              "\u0922": "rh", "\u092b": "f", "\u092f": "y"},
    "vowels": dict(zip(map(chr, [0x905, 0x906, 0x907, 0x908, 0x909, 0x90A, 0x90B, 0x960, 0x90F,
                                 0x910, 0x911, 0x913, 0x914, 0x90D, 0x90E, 0x912]),
                       ["a", "aa", "i", "ee", "u", "oo", "ri", "ri", "e", "ai", "o", "o", "au",
                        "e", "e", "o"])),
    "matras": dict(zip(map(chr, [0x93E, 0x93F, 0x940, 0x941, 0x942, 0x943, 0x944, 0x945, 0x946,
                                 0x947, 0x948, 0x949, 0x94A, 0x94B, 0x94C]),
                       ["aa", "i", "ee", "u", "oo", "ri", "ri", "e", "e", "e", "ai", "o", "o", "o",
                        "au"])),
    "virama": "\u094d", "nukta_sign": "\u093c", "nasal": "\u0902\u0901", "visarga": "\u0903",
    "gem": "", "bearers": "",
    "other": {"\u0964": ".", "\u0965": ".", "\u0950": "om", "\u093d": "", "\u0971": ""},
    "digits": "".join(map(chr, range(0x966, 0x970))),
}

_GURU = {
    "cons": {chr(c): v for c, v in [
        (0xA15, "k"), (0xA16, "kh"), (0xA17, "g"), (0xA18, "gh"), (0xA19, "n"), (0xA1A, "ch"),
        (0xA1B, "chh"), (0xA1C, "j"), (0xA1D, "jh"), (0xA1E, "n"), (0xA1F, "t"), (0xA20, "th"),
        (0xA21, "d"), (0xA22, "dh"), (0xA23, "n"), (0xA24, "t"), (0xA25, "th"), (0xA26, "d"),
        (0xA27, "dh"), (0xA28, "n"), (0xA2A, "p"), (0xA2B, "ph"), (0xA2C, "b"), (0xA2D, "bh"),
        (0xA2E, "m"), (0xA2F, "y"), (0xA30, "r"), (0xA32, "l"), (0xA33, "l"), (0xA35, "v"),
        (0xA36, "sh"), (0xA38, "s"), (0xA39, "h"), (0xA5C, "r")]},
    "pre_nukta": {chr(0xA59): "kh", chr(0xA5A): "gh", chr(0xA5B): "z", chr(0xA5E): "f"},
    "nukta": {chr(0xA38): "sh", chr(0xA16): "kh", chr(0xA17): "gh", chr(0xA1C): "z",
              chr(0xA2B): "f", chr(0xA32): "l"},
    "vowels": dict(zip(map(chr, [0xA05, 0xA06, 0xA07, 0xA08, 0xA09, 0xA0A, 0xA0F, 0xA10, 0xA13,
                                 0xA14]),
                       ["a", "aa", "i", "ee", "u", "oo", "e", "ai", "o", "au"])),
    "matras": dict(zip(map(chr, [0xA3E, 0xA3F, 0xA40, 0xA41, 0xA42, 0xA47, 0xA48, 0xA4B, 0xA4C]),
                       ["aa", "i", "ee", "u", "oo", "e", "ai", "o", "au"])),
    "virama": "\u0a4d", "nukta_sign": "\u0a3c", "nasal": "\u0a02\u0a70", "visarga": "\u0a03",
    "gem": "\u0a71", "bearers": "\u0a73\u0a72",
    "other": {"\u0964": ".", "\u0965": ".", "\u0a74": "ik onkar", "\u0a51": "", "\u0a75": ""},
    "digits": "".join(map(chr, range(0xA66, 0xA70))),
}

_LABIAL = ("p", "b", "m")


def _script(ch):
    o = ord(ch)
    if 0x0900 <= o <= 0x097F:
        return _DEVA
    if 0x0A00 <= o <= 0x0A7F:
        return _GURU
    return None


def _units(word, S):
    units = []
    gem = False
    for ch in word:
        if ch in S["pre_nukta"]:
            c = S["pre_nukta"][ch]
            units.append({"c": (c[0] + c) if gem else c, "base": ch, "v": INHERENT, "nasal": False, "h": False})
            gem = False
        elif ch in S["cons"]:
            c = S["cons"][ch]
            units.append({"c": (c[0] + c) if gem else c, "base": ch, "v": INHERENT, "nasal": False, "h": False})
            gem = False
        elif ch == S["nukta_sign"]:
            if units and units[-1]["base"] in S["nukta"]:
                units[-1]["c"] = S["nukta"][units[-1]["base"]]
        elif ch in S["matras"]:
            if units and units[-1]["v"] in (INHERENT, "") and units[-1].get("bearer", True):
                units[-1]["v"] = S["matras"][ch]
            else:
                units.append({"c": "", "base": "", "v": S["matras"][ch], "nasal": False, "h": False})
        elif ch == S["virama"]:
            if units:
                units[-1]["v"] = ""
        elif ch in S["nasal"]:
            if units:
                units[-1]["nasal"] = True
            else:
                units.append({"c": "", "base": "", "v": "", "nasal": True, "h": False})
        elif ch == S["visarga"]:
            if units:
                units[-1]["h"] = True
        elif S["gem"] and ch == S["gem"]:
            gem = True
        elif ch in S["bearers"]:
            units.append({"c": "", "base": ch, "v": "", "nasal": False, "h": False, "bearer": True})
        elif ch in S["vowels"]:
            units.append({"c": "", "base": ch, "v": S["vowels"][ch], "nasal": False, "h": False})
    # a bare bearer letter with no vowel sign still makes a sound
    for u in units:
        if u.get("bearer") and not u["v"]:
            u["v"] = "u" if u["base"] == "\u0a73" else "e"
    return units


def _deschwa(units):
    n = len(units)

    def has_vowel(u):
        return u["v"] is INHERENT or u["v"] != ""

    last = n - 1
    if n > 1 and units[last]["v"] is INHERENT and not units[last]["nasal"]:
        keep = units[last]["c"] in ("r", "y", "v") and units[last - 1]["v"] == ""
        if not keep:
            units[last]["v"] = ""
    for i in range(n - 2, 0, -1):
        u = units[i]
        if u["v"] is not INHERENT or u["nasal"] or not u["c"]:
            continue
        prev, nxt = units[i - 1], units[i + 1]
        if has_vowel(prev) and has_vowel(nxt) and nxt["c"]:
            u["v"] = ""
    for u in units:
        if u["v"] is INHERENT:
            u["v"] = "a"


def _word(word, S):
    units = _units(word, S)
    if not units:
        return ""
    _deschwa(units)
    out = []
    n = len(units)
    for i, u in enumerate(units):
        c, v = u["c"], u["v"]
        final = i == n - 1
        if c == "j" and i + 1 < n and units[i + 1]["c"] == "n" and units[i + 1]["base"] == "\u091e" and v == "":
            c = "g"
            units[i + 1]["c"] = "y"
        if final and not u["nasal"]:
            v = {"aa": "a", "ee": "i", "oo": "u"}.get(v, v) if n > 1 or c else v
        s = c + v
        if u["nasal"]:
            nxt = units[i + 1]["c"] if i + 1 < n else ""
            if final and v in ("u", "oo"):
                s = c + ("u" if n > 1 else v)
            elif final and v == "e":
                s = c + "ein"
            else:
                s += "m" if nxt.startswith(_LABIAL) and nxt else "n"
        if u["h"]:
            s += "h"
        out.append(s)
    return "".join(out)


_SMOOTH = [
    (re.compile(r"ee(aa|a|e|o|u)"), r"iy\1"),        # thandiyaan, teriyaan
    (re.compile(r"(?<=[bcdfghjklmnpqrstvwxz])i(aa|a)(?=[a-z])"), r"y\1"),  # pyaar, kyaa
    (re.compile(r"oo(aa|a|e)"), r"uv\1"),
    (re.compile(r"(aa|a|o|u)ee"), r"\1i"),           # laainaan
]


def _smooth(s):
    for rx, rep in _SMOOTH:
        s = rx.sub(rep, s)
    return s


_RUN = re.compile("[\u0900-\u097F\u0A00-\u0A7F]+")


def has_indic(text):
    return bool(_RUN.search(text or ""))


def romanize(text):
    if not text or not has_indic(text):
        return text

    def sub(m):
        run = m.group(0)
        S = _script(run[0])
        if run in S["other"]:
            return S["other"][run]
        out = []
        word = ""
        for ch in run:
            if ch in S["other"]:
                if word:
                    out.append(_word(word, S))
                    word = ""
                out.append(S["other"][ch])
            elif ch in S["digits"]:
                if word:
                    out.append(_word(word, S))
                    word = ""
                out.append(str(S["digits"].index(ch)))
            else:
                word += ch
        if word:
            out.append(_word(word, S))
        return "".join(out)

    s = _RUN.sub(lambda m: _smooth(sub(m)), text)
    s = re.sub(r"\s+([.,!?])", r"\1", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    return s[:1].upper() + s[1:]
