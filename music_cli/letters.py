"""Big letters drawn with rounded box-drawing lines (╭─╮), for song titles and lyrics.

Each glyph is 3 columns by 3 rows. scale=2 stretches every glyph to 5 by 5 by
extending its lines, so the strokes stay one line thin and connected.
Anything outside A-Z, 0-9 and a little punctuation makes fits() return False,
and the caller falls back to normal text.
"""

import unicodedata

_G = {
    "A": ("╭─╮", "├─┤", "╵ ╵"), "B": ("┌─╮", "├─┤", "└─╯"), "C": ("╭─╴", "│  ", "╰─╴"),
    "D": ("┌─╮", "│ │", "└─╯"), "E": ("┌─╴", "├╴ ", "└─╴"), "F": ("┌─╴", "├╴ ", "╵  "),
    "G": ("╭─╴", "│╶╮", "╰─╯"), "H": ("╷ ╷", "├─┤", "╵ ╵"), "I": ("╶┬╴", " │ ", "╶┴╴"),
    "J": ("  ╷", "  │", "╰─╯"), "K": ("╷ ╷", "├┬╯", "╵╰╴"), "L": ("╷  ", "│  ", "└─╴"),
    "M": ("╭┬╮", "│╵│", "╵ ╵"), "N": ("┌╮╷", "│││", "╵╰┘"), "O": ("╭─╮", "│ │", "╰─╯"),
    "P": ("┌─╮", "├─╯", "╵  "), "Q": ("╭─╮", "│ │", "╰─┼"), "R": ("┌─╮", "├┬╯", "╵╰╴"),
    "S": ("╭─╴", "╰─╮", "╶─╯"), "T": ("╶┬╴", " │ ", " ╵ "), "U": ("╷ ╷", "│ │", "╰─╯"),
    "V": ("╷  ╷", "╰╮╭╯", " ╰╯ "), "W": ("╷ ╷", "│╷│", "╰┴╯"), "X": ("╲ ╱", " ╳ ", "╱ ╲"),
    "Y": ("╷ ╷", "╰┬╯", " ╵ "), "Z": ("╶─┐", "┌─┘", "└─╴"),
    "0": ("╭─╮", "│ │", "╰─╯"), "1": ("╶┐ ", " │ ", "╶┴╴"), "2": ("╶─╮", "╭─╯", "╰─╴"),
    "3": ("╶─╮", " ─┤", "╶─╯"), "4": ("╷ ╷", "╰─┤", "  ╵"), "5": ("┌─╴", "└─╮", "╶─╯"),
    "6": ("╭─╴", "├─╮", "╰─╯"), "7": ("╶─┐", "  │", "  ╵"), "8": ("╭─╮", "├─┤", "╰─╯"),
    "9": ("╭─╮", "╰─┤", "╶─╯"),
    " ": (" ", " ", " "), ".": (" ", " ", "·"), ",": (" ", " ", "╯"), "'": ("╵", " ", " "),
    "!": ("╷", "│", "·"), "?": ("╶─╮", " ╭╯", " · "), "-": ("   ", "╶─╴", "   "),
    ":": (" ", "·", "·"), "(": ("╭", "│", "╰"), ")": ("╮", "│", "╯"), "&": (" ╷ ", "╶┼╴", " ╵ "),
    "/": ("  ╱", " ╱ ", "╱  "),
}
# a narrow sibling: same strokes, two columns wide where the letter allows it
_NARROW = dict(_G)
_NARROW.update({
    "A": ("╭╮", "├┤", "╵╵"), "B": ("┌╮", "├┤", "└╯"), "C": ("╭╴", "│ ", "╰╴"), "D": ("┌╮", "││", "└╯"),
    "E": ("┌╴", "├╴", "└╴"), "F": ("┌╴", "├╴", "╵ "), "G": ("╭╴", "│╷", "╰╯"), "H": ("╷╷", "├┤", "╵╵"),
    "I": ("╷", "│", "╵"), "J": (" ╷", " │", "╰╯"), "K": ("╷╭", "├┤", "╵╰"), "L": ("╷ ", "│ ", "└╴"),
    "O": ("╭╮", "││", "╰╯"), "P": ("┌╮", "├╯", "╵ "), "Q": ("╭╮", "││", "╰┼"), "R": ("┌╮", "├┤", "╵╰"),
    "S": ("╭╴", "╰╮", "╶╯"), "U": ("╷╷", "││", "╰╯"), "W": ("╷╷╷", "│││", "╰┴╯"), "Z": ("╶┐", "┌┘", "└╴"),
    "0": ("╭╮", "││", "╰╯"), "1": ("╷", "│", "╵"), "2": ("╶╮", "╭╯", "╰╴"), "3": ("╶╮", "╶┤", "╶╯"),
    "4": ("╷╷", "╰┤", " ╵"), "5": ("┌╴", "└╮", "╶╯"), "6": ("╭╴", "├╮", "╰╯"), "7": ("╶┐", " │", " ╵"),
    "8": ("╭╮", "├┤", "╰╯"), "9": ("╭╮", "╰┤", "╶╯"), "?": ("╶╮", " ┤", " ·"),
})
_NARROW["V"] = ("╷  ╷", "╰╮╭╯", " ╰╯ ")
_HEAVY_OF = dict(zip("─│╭╮╰╯┌┐└┘├┤┬┴┼╴╶╵╷", "━┃┏┓┗┛┏┓┗┛┣┫┳┻╋╸╺╹╻"))
_SQUARE_OF = dict(zip("╭╮╰╯", "┌┐└┘"))


def _swap(glyphs, table):
    return {k: tuple("".join(table.get(c, c) for c in row) for row in g) for k, g in glyphs.items()}


FAMILIES = {
    "round": _G,                                   # the title font
    "narrow": _NARROW,
    "heavy": _swap(_G, _HEAVY_OF),
    "square": _swap(_G, _SQUARE_OF),
    "lyric": _swap(_NARROW, _HEAVY_OF),            # the lyrics font: narrow, thick lines
}

_SAME = {"’": "'", "‘": "'", "`": "'", "“": "", "”": "", '"': "", "–": "-", "—": "-", "+": "&"}
# hand-drawn where stretching would look wrong
_BIG = {
    "V": ("╷   ╷", "│   │", "╰╮ ╭╯", " ╰┬╯ ", "  ╵  "),
    "X": ("╷   ╷", "╰╮ ╭╯", " ├─┤ ", "╭╯ ╰╮", "╵   ╵"),
    "/": ("    ╱", "   ╱ ", "  ╱  ", " ╱   ", "╱    "),
}

# which sides each line character reaches: up, down, left, right
_ARMS = {
    "─": "lr", "│": "ud", "╭": "dr", "╮": "dl", "╰": "ur", "╯": "ul", "┌": "dr", "┐": "dl",
    "└": "ur", "┘": "ul", "├": "udr", "┤": "udl", "┬": "lrd", "┴": "lru", "┼": "udlr",
    "╴": "l", "╶": "r", "╵": "u", "╷": "d",
}
_ARMS.update({_HEAVY_OF[k]: v for k, v in _ARMS.items() if k in _HEAVY_OF})


def _fill(c, side):
    """The line to put next to c on that side, or a space."""
    arms = _ARMS.get(c, "")
    if side not in arms:
        return " "
    heavy = c in _HEAVY_OF.values()
    return ("━" if heavy else "─") if side == "r" else ("┃" if heavy else "│")


def _stretch(rows):
    """3x3 glyph -> 5x5: add a column after the 1st and 2nd, then a row after the 1st and 2nd."""
    wide = []
    for r in rows:
        out = ""
        for i, c in enumerate(r):
            out += c
            if i < len(r) - 1 and i < 2:
                out += _fill(c, "r")
        wide.append(out)
    tall = []
    for i, r in enumerate(wide):
        tall.append(r)
        if i < 2:
            tall.append("".join(_fill(c, "d") for c in r))
    return tuple(tall)


def _norm(ch):
    if ch in _SAME:
        return _SAME[ch]
    up = ch.upper()
    if up in _G:
        return up
    base = unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode().upper()
    return base if base and all(b in _G for b in base) else None


_CACHE = {}


def _glyphs(text, scale, family="round"):
    key = (text, scale, family)
    if key in _CACHE:
        return _CACHE[key]
    table = FAMILIES.get(family, _G)
    out = []
    for ch in text:
        n = _norm(ch)
        if n is None:
            out = None
            break
        for c in n:
            g = table[c]
            if scale == 2:
                big = _BIG.get(c) if family in ("round", "square") else None
                g = big or _stretch(g)
            out.append(g)
    if len(_CACHE) > 512:
        _CACHE.clear()
    _CACHE[key] = out
    return out


def rows_for(scale):
    return 5 if scale == 2 else 3


def width(text, scale=1, family="round"):
    gs = _glyphs(text.strip(), scale, family)
    if gs is None:
        return None
    return sum(len(g[0]) for g in gs) + max(0, len(gs) - 1)


def fits(text, w, scale=1, family="round"):
    n = width(text, scale, family)
    return n is not None and 0 < n <= w


def draw(cv, x, y, text, fg, bg=None, scale=1, attr=0, family="round"):
    """Draw text in big letters at (x, y). fg is a colour or a function of the column offset."""
    gs = _glyphs(text.strip(), scale, family)
    if not gs:
        return 0
    col = 0
    for g in gs:
        for r, line in enumerate(g):
            for i, c in enumerate(line):
                if c != " ":
                    colour = fg(col + i) if callable(fg) else fg
                    cv.put(x + col + i, y + r, c, (colour, bg, attr))
        col += len(g[0]) + 1
    return col - 1


def _greedy(words, w, scale, family="round"):
    lines, cur = [], ""
    for word in words:
        cand = (cur + " " + word).strip()
        if fits(cand, w, scale, family):
            cur = cand
            continue
        if not fits(word, w, scale, family):
            return None
        if cur:
            lines.append(cur)
        cur = word
    if cur:
        lines.append(cur)
    return lines or None


def wrap(text, w, scale=1, family="round"):
    """Split text into lines that fit w in big letters, evened out so the last line
    isn't left with one word. None if a word can't fit."""
    words = text.split()
    lines = _greedy(words, w, scale, family)
    if not lines or len(lines) == 1:
        return lines
    lo, hi = 1, w
    while lo < hi:
        mid = (lo + hi) // 2
        trial = _greedy(words, mid, scale, family)
        if trial and len(trial) <= len(lines):
            hi = mid
        else:
            lo = mid + 1
    return _greedy(words, lo, scale, family)
