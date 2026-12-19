"""Terminal layer: key input, colours, a cell canvas and flicker-free drawing.

Works on POSIX terminals (Linux, macOS, Termux) and on Windows consoles
(Windows Terminal, PowerShell, cmd) without curses.
"""

import os
import shutil
import sys
import time
import unicodedata

from .config import IS_TERMUX, IS_WINDOWS

if IS_WINDOWS:
    import ctypes
    import msvcrt
else:
    import codecs
    import select
    import termios
    import tty

# ---------------------------------------------------------------- text width

_WIDTH = {}


def cwidth(ch):
    o = ord(ch)
    if 32 <= o < 0x300:
        return 1
    w = _WIDTH.get(ch)
    if w is None:
        if o < 32 or 0x7F <= o < 0xA0:
            w = 0
        elif unicodedata.combining(ch) or unicodedata.category(ch) in ("Mn", "Me", "Cf"):
            w = 0
        elif 0xFE00 <= o <= 0xFE0F:
            w = 0
        elif unicodedata.east_asian_width(ch) in ("W", "F"):
            w = 2
        else:
            w = 1
        _WIDTH[ch] = w
    return w


def swidth(s):
    return sum(cwidth(c) for c in s)


def clip(s, width, ellipsis="…"):
    """Cut s to at most `width` columns."""
    if width <= 0:
        return ""
    if swidth(s) <= width:
        return s
    out, w = [], 0
    limit = width - swidth(ellipsis)
    for c in s:
        cw = cwidth(c)
        if w + cw > limit:
            break
        out.append(c)
        w += cw
    return "".join(out).rstrip() + ellipsis


def wrap(s, width):
    """Word-wrap s into lines no wider than `width` columns."""
    if width <= 1:
        return [s]
    lines, cur, cw = [], [], 0
    for word in s.split():
        ww = swidth(word)
        if cur and cw + 1 + ww > width:
            lines.append(" ".join(cur))
            cur, cw = [], 0
        while ww > width:  # a single very long word
            lines.append(clip(word, width, ""))
            word = word[len(clip(word, width, "")):]
            ww = swidth(word)
        cur.append(word)
        cw = cw + (1 if cw else 0) + ww
    if cur:
        lines.append(" ".join(cur))
    return lines or [""]


# ---------------------------------------------------------------- colours

BOLD, DIM, ITALIC = 1, 2, 4


def detect_color_mode(pref="auto"):
    if pref in ("truecolor", "256"):
        return pref
    env = os.environ
    if env.get("COLORTERM", "").lower() in ("truecolor", "24bit"):
        return "truecolor"
    if env.get("TERM_PROGRAM") == "Apple_Terminal":
        return "256"
    if IS_WINDOWS or IS_TERMUX or env.get("WT_SESSION"):
        return "truecolor"
    if env.get("TERM_PROGRAM") in ("iTerm.app", "WezTerm", "vscode", "ghostty", "Hyper", "Tabby"):
        return "truecolor"
    term = env.get("TERM", "")
    if any(t in term for t in ("kitty", "alacritty", "foot", "wezterm", "ghostty", "direct")):
        return "truecolor"
    if env.get("VTE_VERSION") or env.get("KONSOLE_VERSION"):
        return "truecolor"
    return "256"


_CUBE = (0, 95, 135, 175, 215, 255)


def _to256(rgb):
    r, g, b = rgb

    def near(v):
        return min(range(6), key=lambda i: abs(_CUBE[i] - v))

    ri, gi, bi = near(r), near(g), near(b)
    cube = (_CUBE[ri], _CUBE[gi], _CUBE[bi])
    gray_i = max(0, min(23, round((sum(rgb) / 3 - 8) / 10)))
    gv = 8 + 10 * gray_i
    d_cube = sum((a - c) ** 2 for a, c in zip(rgb, cube))
    d_gray = sum((a - gv) ** 2 for a in rgb)
    if d_gray < d_cube:
        return 232 + gray_i
    return 16 + 36 * ri + 6 * gi + bi


class Palette:
    """Turns style tuples (fg, bg, attrs) into SGR escape strings."""

    def __init__(self, mode):
        self.mode = mode
        self._cache = {}

    def _c(self, rgb, base):
        if self.mode == "truecolor":
            return "%d;2;%d;%d;%d" % (base, rgb[0], rgb[1], rgb[2])
        return "%d;5;%d" % (base, _to256(rgb))

    def sgr(self, style):
        s = self._cache.get(style)
        if s is None:
            parts = ["0"]
            if style:
                fg, bg, attrs = style
                if attrs & BOLD:
                    parts.append("1")
                if attrs & DIM:
                    parts.append("2")
                if attrs & ITALIC:
                    parts.append("3")
                if fg:
                    parts.append(self._c(fg, 38))
                if bg:
                    parts.append(self._c(bg, 48))
            s = "\x1b[" + ";".join(parts) + "m"
            if len(self._cache) > 20000:
                self._cache.clear()
            self._cache[style] = s
        return s


def mix(a, b, t):
    """Blend colour a toward b by t (0..1)."""
    return (
        int(a[0] + (b[0] - a[0]) * t),
        int(a[1] + (b[1] - a[1]) * t),
        int(a[2] + (b[2] - a[2]) * t),
    )


# ---------------------------------------------------------------- canvas


class Canvas:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.ch = [[" "] * w for _ in range(h)]
        self.st = [[None] * w for _ in range(h)]

    def put(self, x, y, s, style=None):
        """Write text at (x, y); returns the column after it."""
        if not 0 <= y < self.h:
            return x
        row, srow, w = self.ch[y], self.st[y], self.w
        for c in s:
            cw = cwidth(c) if ord(c) >= 0x300 or ord(c) < 32 else 1
            if cw == 0:
                if 0 < x <= w and row[x - 1] != "":
                    row[x - 1] += c
                continue
            if x + cw > w:
                break
            if x >= 0:
                row[x] = c
                srow[x] = style
                if cw == 2:
                    row[x + 1] = ""
                    srow[x + 1] = style
            x += cw
        return x

    def center(self, x, y, width, s, style=None):
        s = clip(s, width)
        return self.put(x + max(0, (width - swidth(s)) // 2), y, s, style)

    def right(self, x, y, width, s, style=None):
        s = clip(s, width)
        return self.put(x + width - swidth(s), y, s, style)

    def fill_bg(self, x, y, w, h, bg):
        """Give a rectangle a background colour, keeping its text."""
        for yy in range(max(0, y), min(self.h, y + h)):
            srow = self.st[yy]
            for xx in range(max(0, x), min(self.w, x + w)):
                st = srow[xx]
                srow[xx] = (st[0], bg, st[2]) if st else (None, bg, 0)

    def row_text(self, y, pal):
        out, cur = [], -1
        for c, s in zip(self.ch[y], self.st[y]):
            if c == "":
                continue
            if s != cur:
                out.append(pal.sgr(s))
                cur = s
            out.append(c)
        out.append("\x1b[0m")
        return "".join(out)


# ---------------------------------------------------------------- terminal


_WIN_KEYS = {
    "H": "up", "P": "down", "K": "left", "M": "right", "G": "home", "O": "end",
    "I": "pgup", "Q": "pgdn", "S": "delete", "s": "ctrl-left", "t": "ctrl-right",
}
_CSI_KEYS = {"A": "up", "B": "down", "C": "right", "D": "left", "H": "home", "F": "end",
             "Z": "shift-tab"}
_TILDE_KEYS = {"1": "home", "7": "home", "4": "end", "8": "end", "5": "pgup", "6": "pgdn",
               "3": "delete", "2": "insert"}


class Terminal:
    def __init__(self, color_pref="auto"):
        self.pal = Palette(detect_color_mode(color_pref))
        self.out = sys.stdout
        self._prev = []
        self._size = None
        self._pending = ""
        self._old = None
        self.bg = None            # terminal background colour, if the terminal tells us
        self._osc_until = 0.0
        if not IS_WINDOWS:
            self._dec = codecs.getincrementaldecoder("utf-8")("ignore")

    # -- setup
    def __enter__(self):
        if IS_WINDOWS:
            self._win_setup()
        else:
            fd = sys.stdin.fileno()
            self._old = termios.tcgetattr(fd)
            tty.setcbreak(fd)
        self.write("\x1b[?1049h\x1b[?25l\x1b[?7l\x1b[?2004h\x1b[2J")
        if not IS_WINDOWS:
            self.write("\x1b]11;?\x1b\\")  # ask for the background colour
            self._osc_until = time.monotonic() + 2.0
        self.flush()
        return self

    def __exit__(self, *exc):
        self.restore()

    def restore(self):
        try:
            self.write("\x1b[?2004l\x1b[?7h\x1b[0m\x1b[2J\x1b[?25h\x1b[?1049l")
            self.flush()
        except (OSError, ValueError):
            pass
        if self._old is not None:
            try:
                termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, self._old)
            except (OSError, termios.error):
                pass
            self._old = None

    def _win_setup(self):
        k32 = ctypes.windll.kernel32
        k32.GetStdHandle.restype = ctypes.c_void_p
        k32.GetConsoleMode.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        k32.SetConsoleMode.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        h = k32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if k32.GetConsoleMode(h, ctypes.byref(mode)):
            k32.SetConsoleMode(h, mode.value | 0x0004 | 0x0001)  # VT processing
        k32.SetConsoleOutputCP(65001)
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass

    def write(self, s):
        self.out.write(s)

    def flush(self):
        self.out.flush()

    def size(self):
        s = shutil.get_terminal_size((80, 24))
        return max(s.columns, 20), max(s.lines, 6)

    # -- drawing
    def present(self, canvas):
        """Draw only the rows that changed since the last frame."""
        if self._size != (canvas.w, canvas.h):
            self._size = (canvas.w, canvas.h)
            self._prev = []
            self.write("\x1b[0m\x1b[2J")
        parts = []
        prev = self._prev
        for y in range(canvas.h):
            key = (canvas.ch[y], canvas.st[y])
            if y < len(prev) and prev[y] == key:
                continue
            parts.append("\x1b[%d;1H" % (y + 1))
            parts.append(canvas.row_text(y, self.pal))
        self._prev = [(canvas.ch[y], canvas.st[y]) for y in range(canvas.h)]
        if parts:
            self.write("\x1b[?2026h" + "".join(parts) + "\x1b[?2026l")
            self.flush()

    def invalidate(self):
        self._size = None

    # -- input
    def read_keys(self, timeout):
        """Wait up to `timeout` seconds; return a list of key names.

        Printable keys come back as the character itself. Pasted text comes
        back as ("paste", text).
        """
        if IS_WINDOWS:
            return self._win_keys(timeout)
        fd = sys.stdin.fileno()
        try:
            r, _, _ = select.select([fd], [], [], max(0.0, timeout))
        except (InterruptedError, OSError):
            return []
        if not r:
            return []
        data = os.read(fd, 4096)
        # escape sequences can arrive split; give the rest a moment
        if data.endswith(b"\x1b") or (b"\x1b[200~" in data and b"\x1b[201~" not in data):
            r, _, _ = select.select([fd], [], [], 0.03)
            if r:
                data += os.read(fd, 65536)
        self._pending += self._dec.decode(data)
        return self._parse()

    def _parse(self):
        s, keys, i = self._pending, [], 0
        while i < len(s):
            c = s[i]
            if c == "\x1b":
                if s.startswith("\x1b[200~", i):
                    end = s.find("\x1b[201~", i)
                    if end < 0:
                        if len(s) - i > 100000:
                            keys.append(("paste", s[i + 6:]))
                            i = len(s)
                        break
                    keys.append(("paste", s[i + 6:end]))
                    i = end + 6
                    continue
                if i + 1 >= len(s):
                    keys.append("esc")
                    i += 1
                    continue
                nxt = s[i + 1]
                if nxt == "]" and time.monotonic() < self._osc_until:
                    ends = [e for e in (s.find("\x07", i), s.find("\x1b\\", i + 1)) if e >= 0]
                    if not ends:
                        break
                    end = min(ends)
                    self._osc(s[i + 2:end])
                    i = end + (1 if s[end] == "\x07" else 2)
                    continue
                if nxt in "[O":
                    j = i + 2
                    while j < len(s) and not ("@" <= s[j] <= "~"):
                        j += 1
                    if j >= len(s):
                        break
                    params, final = s[i + 2:j], s[j]
                    if final == "~":
                        keys.append(_TILDE_KEYS.get(params.split(";")[0], "unknown"))
                    elif final in _CSI_KEYS:
                        k = _CSI_KEYS[final]
                        if params.endswith(";5") and k in ("left", "right"):
                            k = "ctrl-" + k
                        keys.append(k)
                    i = j + 1
                    continue
                keys.append("esc")
                i += 1
                continue
            if c in "\r\n":
                keys.append("enter")
            elif c in "\x7f\x08":
                keys.append("backspace")
            elif c == "\t":
                keys.append("tab")
            elif c == "\x03":
                raise KeyboardInterrupt
            elif ord(c) < 32:
                keys.append("ctrl-" + chr(ord(c) + 96))
            else:
                keys.append(c)
            i += 1
        self._pending = s[i:]
        return keys

    def _osc(self, body):
        if body.startswith("11;rgb:"):
            try:
                parts = body[7:].split("/")
                self.bg = tuple(int(p[:4], 16) * 255 // (16 ** len(p[:4]) - 1) for p in parts[:3])
            except (ValueError, ZeroDivisionError):
                pass

    def _win_keys(self, timeout):
        end = time.monotonic() + max(0.0, timeout)
        keys = []
        while True:
            while msvcrt.kbhit():
                c = msvcrt.getwch()
                if c in ("\x00", "\xe0"):
                    keys.append(_WIN_KEYS.get(msvcrt.getwch(), "unknown"))
                elif c == "\r":
                    keys.append("enter")
                elif c == "\x08":
                    keys.append("backspace")
                elif c == "\x1b":
                    keys.append("esc")
                elif c == "\t":
                    keys.append("tab")
                elif c == "\x03":
                    raise KeyboardInterrupt
                elif ord(c) < 32:
                    keys.append("ctrl-" + chr(ord(c) + 96))
                else:
                    keys.append(c)
            if keys or time.monotonic() >= end:
                return keys
            time.sleep(0.008)
