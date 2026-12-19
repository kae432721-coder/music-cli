#!/usr/bin/env python3
from music_eq import eq, EQ
import socket, json, time, sys, os, re, select, termios, tty, shutil, threading
import urllib.request, urllib.parse

SOCK = os.path.expanduser("~/.mpvsock")
# ---- COLORS (change these) ----
R   = "\033[0m"
ACC = "\033[38;2;96;165;250m"       # title icon + progress bar
HI  = "\033[1;38;2;255;255;255m"    # current lyric line
DIM = "\033[38;2;100;116;139m"      # other lyric lines

class MPV:
    def __init__(self):
        self.s = socket.socket(socket.AF_UNIX)
        for _ in range(150):        # wait up to 30s for mpv
            try:
                self.s.connect(SOCK); break
            except OSError:
                time.sleep(0.2)
        else:
            sys.exit("mpv socket not found")
        self.s.settimeout(1)
        self.buf = b""; self.rid = 0
    def cmd(self, *a):
        self.rid += 1
        self.s.sendall(json.dumps({"command": list(a), "request_id": self.rid}).encode() + b"\n")
        while True:
            while b"\n" in self.buf:
                line, self.buf = self.buf.split(b"\n", 1)
                try: d = json.loads(line)
                except Exception: continue
                if d.get("request_id") == self.rid:
                    return d.get("data")
            try: chunk = self.s.recv(65536)
            except socket.timeout: return None
            if not chunk: raise SystemExit
            self.buf += chunk
    def get(self, p): return self.cmd("get_property", p)

def clean(t):
    t = re.sub(r"[\(\[].*?[\)\]]", "", t)
    t = t.split("|")[0]
    return re.sub(r"\s+", " ", t).strip()

def parse(txt):
    r = []
    for l in txt.splitlines():
        m = re.match(r"\[(\d+):(\d+(?:\.\d+)?)\](.*)", l)
        if m: r.append((int(m[1]) * 60 + float(m[2]), m[3].strip()))
    return r

def fetch(title, state):
    try:
        q = urllib.parse.urlencode({"q": clean(title)})
        with urllib.request.urlopen("https://lrclib.net/api/search?" + q, timeout=8) as f:
            for item in json.load(f):
                if item.get("syncedLyrics"):
                    if state["title"] == title:
                        state["lyr"] = parse(item["syncedLyrics"])
                    return
    except Exception:
        pass

def fmt(s):
    s = int(s or 0); return f"{s//60}:{s%60:02d}"

def load_theme():
    global ACC
    try:
        c = json.load(open(os.path.expanduser("~/.cache/music_theme.json")))["acc"]
        ACC = "\033[38;2;%d;%d;%dm" % tuple(c)
    except Exception:
        pass

def status(m):
    g=m.get
    v=g("volume") or 0; sp=g("speed") or 1
    a=g("ab-loop-a"); b=g("ab-loop-b"); lf=g("loop-file")
    P=["vol %d%%" % v]
    if g("mute"): P.append("MUTED")
    if lf not in (None,"no",False): P.append("loop track")
    if a not in (None,"no"): P.append("A-B loop" if b not in (None,"no") else "A set")
    if abs(sp-1)>0.01: P.append("%.2gx" % sp)
    return ACC+" · ".join(P)+R

ST = {"s": ""}

def render(title, pos, dur, paused, lyr):
    cols, rows = shutil.get_terminal_size()
    icon = "❚❚" if paused else "▶"
    out = [f"{ACC}  ♪  {HI}{title[:cols-8]}{R}"]
    w = max(cols - 20, 10)
    f = min(int(w * pos / dur), w) if dur else 0
    out.append(f"  {ACC}{icon} " + "━" * f + "●" + "─" * (w - f) + f" {DIM}{fmt(pos)} / {fmt(dur)}{R}")
    out.append("  " + ST["s"])
    h = max(rows - len(out) - 1, 1)
    if lyr:
        idx = max([i for i, (t, _) in enumerate(lyr) if t <= pos] or [0])
        start = max(0, min(idx - h // 2, len(lyr) - h))
        for i in range(start, min(start + h, len(lyr))):
            out.append((HI if i == idx else DIM) + lyr[i][1][:cols-2].center(cols) + R)
    else:
        out.append(DIM + "no synced lyrics found".center(cols) + R)
    return "\033[H" + "".join(l + "\033[K\n" for l in out) + "\033[J"

def main():
    mpv = MPV()
    state = {"title": None, "lyr": []}
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    tty.setcbreak(fd)
    sys.stdout.write("\033[?25l\033[2J")
    try:
        while True:
            title = mpv.get("media-title") or "Loading..."
            pos = mpv.get("time-pos") or 0
            dur = mpv.get("duration") or 0
            paused = mpv.get("pause")
            load_theme()
            ST['s']=status(mpv)
            if title != state["title"]:
                state["title"] = title; state["lyr"] = []
                threading.Thread(target=fetch, args=(title, state), daemon=True).start()
            sys.stdout.write(render(title, pos, dur, paused, state["lyr"]))
            sys.stdout.flush()
            if select.select([sys.stdin], [], [], 0.2)[0]:
                k = os.read(fd, 8)
                if k == b'q': mpv.cmd('quit'); break
                m = {b' ':'SPACE', b'\x1b[A':'UP', b'\x1b[B':'DOWN', b'\x1b[C':'RIGHT', b'\x1b[D':'LEFT'}
                if k in (b'b',b'B',b't',b'T',b'e'): eq(mpv, k.decode()); continue
                n = m.get(k)
                if n or not k.startswith(b'\x1b'):
                    for c in ([n] if n else k.decode(errors='ignore')): mpv.cmd('keypress', c)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        sys.stdout.write("\033[?25h\033[0m")

main()