"""The player: queue, playback logic, keys and the adaptive screen layout."""

import hashlib
import os
import queue as _queue
import random
import time
from concurrent.futures import ThreadPoolExecutor

from . import letters
from . import theme as thememod
from . import config, lyrics as lyrmod
from .analyzer import Analyzer
from .config import CACHE, IS_TERMUX, SETTINGS, log
from .control import ControlServer
from .library import Library
from .mpv import Mpv, MpvError
from .sources import Track, YouTube, describe_target, is_url
from .term import BOLD, Canvas, Terminal, clip, mix, swidth, wrap
from .viz import BEAT_STYLES, STYLES, BeatFX, Visualizer

REPEAT = ("off", "all", "one")
HELP = [
    ("space", "play / pause"), ("← →", "back / forward 5 s"), ("0–9", "jump to 0–90 %"),
    ("n  p", "next / previous"), ("↑ ↓  + -", "volume"), ("m", "mute"),
    ("l", "like / unlike"), ("d", "download for offline"), ("u  tab", "queue"),
    ("/", "search and add"), ("r", "repeat: off, all, one"), ("s", "shuffle up next"),
    ("v", "visualizer: bars, wave, off"), ("f", "on beats: colour, glow, off"),
    ("c", "layout: stage, sing, split"),
    ("b B", "bass down / up"),
    ("t T", "treble down / up"), ("e", "reset bass and treble"), ("[ ]", "lyrics earlier / later"),
    ("?", "this help"), ("q", "quit"),
]


def fmt_time(s):
    s = int(max(0, s or 0))
    if s >= 3600:
        return "%d:%02d:%02d" % (s // 3600, s % 3600 // 60, s % 60)
    return "%d:%02d" % (s // 60, s % 60)


class App:
    def __init__(self, target, shuffle=False):
        self.target = target
        self.shuffle_start = shuffle
        self.yt = YouTube()
        self.lib = Library()
        self.an = Analyzer()
        self.viz = Visualizer()
        self.fx = BeatFX()
        self.theme = thememod.default_theme(SETTINGS.get("accent"))
        self.base_theme = self.theme
        self.queue = []
        self.idx = -1
        self.track = None
        self.loading = None           # text shown while a song is being fetched
        self.finished = False
        self.expect_path = None
        self.next_src = None          # (queue index, source) handed to mpv for gapless
        self.play_token = 0
        self.lyrics = None
        self.lyrics_state = "idle"
        self._wrapped = (None, None, None)
        self.overlay = None           # None | help | queue | search
        self.q_sel = 0
        self.q_top = 0
        self.search = {"text": "", "results": None, "busy": False, "sel": 0, "last": None,
                       "back": None}
        self.toast = None
        self.repeat = "off"
        self.eq = {"bass": 0, "treble": 0}
        self.downloading = {}
        self.played = set()
        self.related_for = set()
        self.viz_src = {"key": None, "since": 0.0, "next_check": 0.0, "state": None}
        self.posted = _queue.Queue()
        self.pool = ThreadPoolExecutor(max_workers=4)
        self.running = True
        self.mpv = None
        self.term = None
        self.notifier = None
        self.ctl = None
        self.last_pause = None
        self.skip_when_ready = False

    # ------------------------------------------------------------ plumbing
    def post(self, fn):
        self.posted.put(fn)

    def bg(self, fn, *args, done=None, fail=None):
        def run():
            try:
                r = fn(*args)
            except Exception as e:  # report on the UI thread
                if fail:
                    self.post(lambda e=e: fail(e))
                return
            if done:
                self.post(lambda r=r: done(r))
        self.pool.submit(run)

    def say(self, text, secs=2.6):
        self.toast = (text, time.monotonic() + secs)

    def cmd(self, *args):
        if self.mpv:
            return self.mpv.try_command(*args)
        return None

    # ------------------------------------------------------------ queue
    def start_target(self, target, mode="play"):
        """mode: play (start now), next (after current), end (append)."""
        kind, val = describe_target(target)
        if kind == "tracks":
            if not val:
                self.say("Nothing playable found in “%s”" % clip(target, 40))
                return
            self.enqueue(val, mode)
        elif kind == "playlist-url":
            if mode == "play" and not self.track:
                self.loading = "Loading playlist…"
            self.say("Loading playlist…")
            self.bg(self.yt.playlist, val, done=lambda ts: self.enqueue(ts, mode),
                    fail=lambda e: self.fail_loading("Couldn't load that playlist: %s" % e))
        else:
            self.enqueue([Track(title=val, query=val)], mode)

    def fail_loading(self, msg):
        self.loading = None
        self.say(msg, 5)

    def enqueue(self, tracks, mode="end"):
        if not tracks:
            self.fail_loading("That playlist is empty")
            return
        for t in tracks:
            if not t.local:
                p = self.lib.local_copy(t)
                if p:
                    t.local = p
        if self.shuffle_start and not self.queue:
            random.shuffle(tracks)
        pos = len(self.queue) if (mode == "end" or self.idx < 0) else self.idx + 1
        self.queue[pos:pos] = tracks
        if mode == "play" or self.idx < 0 or self.finished:
            self.play(pos)
        else:
            self.refresh_prefetch()
            if mode == "next":
                self.say("Up next: %s" % tracks[0].label() if len(tracks) == 1
                         else "Added %d songs after this one" % len(tracks))
            else:
                self.say("Added to queue: %s" % tracks[0].label() if len(tracks) == 1
                         else "Added %d songs to the queue" % len(tracks))

    def next_index(self, i=None):
        i = self.idx if i is None else i
        n = len(self.queue)
        for step in range(1, n + 1):
            j = i + step
            if j >= n:
                if self.repeat != "all":
                    return None
                j %= n
            if j == i:
                return None
            if not self.queue[j].bad:
                return j
        return None

    def play(self, i):
        if not 0 <= i < len(self.queue):
            return
        self.idx = i
        self.finished = False
        self.skip_when_ready = False
        t = self.queue[i]
        log("play", i, t.label())
        self.play_token += 1
        token = self.play_token
        self.next_src = None
        self.show_track(t)
        if t.needs_resolve():
            self.loading = "Finding “%s”…" % clip(t.query, 40) if t.query and not t.url else "Loading…"
            self.bg(self.yt.resolve, t, done=lambda _: self.load(token, i),
                    fail=lambda e: self.resolve_failed(token, i, e))
        else:
            self.load(token, i)

    def resolve_failed(self, token, i, err):
        if token != self.play_token:
            return
        t = self.queue[i]
        t.bad = True
        log("resolve failed", i, err)
        self.say("Couldn't load “%s”: %s" % (clip(t.label(), 30), clip(str(err), 60)), 5)
        self.loading = None
        nxt = self.next_index(i)
        if nxt is not None and nxt != i:
            self.play(nxt)
        else:
            self.finished = True

    def load(self, token, i):
        if token != self.play_token:
            return
        t = self.queue[i]
        self.show_track(t)
        self.loading = "Starting…"
        self.expect_path = t.source()
        self.mpv.reset_position()
        self.cmd("loadfile", t.source(), "replace")
        self.cmd("set_property", "pause", False)
        self.cmd("set_property", "loop-file", "inf" if self.repeat == "one" else "no")

    def show_track(self, t):
        if self.track is not t:
            self.track = t
            self.lyrics, self.lyrics_state = None, "idle"
            self.viz.reset()
            self.fx.reset()
            if not SETTINGS.get("accent"):
                self.theme = thememod.theme_for_song(t.key())

    def on_file_loaded(self):
        path = self.mpv.get("path")
        if self.next_src and path == self.next_src[1] and path != self.expect_path:
            self.idx = self.next_src[0]
        elif path != self.expect_path:
            return
        self.next_src = None
        self.expect_path = None
        t = self.queue[self.idx]
        log("started", self.idx, t.label(), path)
        self.show_track(t)
        self.loading = None
        if t.local:
            meta = self.mpv.get("metadata") or {}
            low = {k.lower(): v for k, v in meta.items()}
            t.track = low.get("title") or t.track
            t.title = low.get("title") or t.title
            t.artist = low.get("artist") or low.get("album_artist") or t.artist
        if not t.duration:
            t.duration = self.mpv.get("duration") or 0
        self.played.add(t.key())
        self.lyrics_state = "loading"
        self.bg(lyrmod.fetch, t, done=lambda ly, t=t: self.got_lyrics(t, ly),
                fail=lambda e, t=t: self.got_lyrics(t, None, e))
        self.viz_src = {"key": t.key(), "since": time.monotonic(), "next_check": 0.0, "state": None}
        if t.local:
            self.an.start(t.key(), t.local)
            self.viz_src["state"] = "started"
        self.pool.submit(self.lib.log_play, t)
        self.refresh_prefetch()
        self.update_notification(force=True)

    def got_lyrics(self, t, ly, err=None):
        if t is not self.track:
            return
        self.lyrics = ly
        self.lyrics_state = "ok" if ly else ("error" if err else "none")
        self._wrapped = (None, None, None)

    def refresh_prefetch(self):
        """Hand mpv the next song early so it plays without a gap."""
        if not self.track or self.loading or self.idx < 0:
            return
        j = self.next_index()
        if j is None:
            self.cmd("playlist-clear")
            self.next_src = None
            self.maybe_autoplay()
            return
        t = self.queue[j]
        token = self.play_token

        def append(_=None):
            if token != self.play_token or self.next_index() != j or self.queue[j] is not t:
                return
            src = t.source()
            if self.next_src == (j, src):
                return
            self.cmd("playlist-clear")
            self.cmd("loadfile", src, "append")
            self.next_src = (j, src)
            log("prefetched", j, t.label())

        def failed(e):
            log("prefetch failed", j, e)
            t.bad = True
            if token == self.play_token:
                self.refresh_prefetch()

        if t.needs_resolve():
            self.bg(self.yt.resolve, t, done=append, fail=failed)
        else:
            append()

    def maybe_autoplay(self):
        if not SETTINGS.get("autoplay", True) or self.repeat != "off":
            return
        seed = next((x for x in reversed(self.queue[: self.idx + 1]) if x.id), None)
        if not seed or seed.id in self.related_for:
            return
        self.related_for.add(seed.id)

        def add(tracks):
            keys = {x.key() for x in self.queue} | self.played
            fresh = [x for x in tracks if x.key() not in keys][:10]
            for x in fresh:
                x.origin = "autoplay"
            if fresh:
                self.queue.extend(fresh)
                if self.finished or self.skip_when_ready:
                    self.skip_when_ready = False
                    self.play(len(self.queue) - len(fresh))
                else:
                    self.refresh_prefetch()

        self.bg(self.yt.related, seed.id, done=add, fail=lambda e: None)

    def go_next(self):
        j = self.next_index()
        if j is None:
            if SETTINGS.get("autoplay", True) and self.repeat == "off":
                self.say("Finding something similar…")
                self.skip_when_ready = True
                self.maybe_autoplay()
            else:
                self.say("That was the last song")
            return
        self.play(j)

    def go_prev(self):
        if self.finished:
            self.play(self.idx)
            return
        pos = self.mpv.position() or 0
        j = self.idx - 1
        while j >= 0 and self.queue[j].bad:
            j -= 1
        if pos > 3 or j < 0:
            self.cmd("seek", 0, "absolute")
        else:
            self.play(j)

    def on_idle(self):
        """mpv ran out of things to play."""
        if self.loading or self.finished or not self.track or self.expect_path:
            return
        j = self.next_index()
        if j is not None:
            self.play(j)
        else:
            self.finished = True
            self.maybe_autoplay()

    # ------------------------------------------------------------ visualizer source
    def tick_viz_source(self):
        """For streams: once mpv has the whole song cached, dump it and analyse that."""
        vs = self.viz_src
        t = self.track
        if not t or vs["state"] or vs["key"] != t.key() or SETTINGS.get("viz_style") == "off":
            return
        now = time.monotonic()
        if now < vs["next_check"]:
            return
        vs["next_check"] = now + 1.0
        st = self.mpv.get("demuxer-cache-state") or {}
        ranges = st.get("seekable-ranges") or []
        complete = st.get("eof-cached") and ranges and ranges[0].get("start", 99) <= 1.0
        if complete:
            vs["state"] = "dumping"
            end = "%.3f" % ranges[0].get("end", 0)
            path = str(CACHE / "viz" / (hashlib.sha1(t.key().encode()).hexdigest()[:12] + ".mkv"))
            key = t.key()

            def dump():
                self.mpv.command("dump-cache", "0", end, path, timeout=30)
                return path

            def ok(p):
                log("dumped cache", p, os.path.getsize(p) if os.path.exists(p) else -1)
                if os.path.exists(p) and os.path.getsize(p) > 1000:
                    a = self.an.start(key, p)
                    self.pool.submit(_remove_when_done, a, p)
                elif self.track and self.track.key() == key and self.track.stream:
                    self.an.start(key, self.track.stream)

            def bad(e):
                log("dump-cache failed", e)
                if self.track and self.track.key() == key and self.track.stream:
                    self.an.start(key, self.track.stream)

            self.bg(dump, done=ok, fail=bad)
        elif now - vs["since"] > 20 and t.stream:
            vs["state"] = "stream"
            self.an.start(t.key(), t.stream)

    # ------------------------------------------------------------ actions
    def toggle_like(self):
        if not self.track:
            return
        liked = self.lib.toggle_like(self.track)
        self.say("Added to liked songs" if liked else "Removed from liked songs")

    def download(self):
        t = self.track
        if not t:
            return
        if t.local:
            self.say("This song is already on your device")
            return
        key = t.key()
        if key in self.downloading:
            return
        self.downloading[key] = 0.0
        self.say("Downloading “%s”…" % clip(t.label(), 30))

        def prog(f):
            self.downloading[key] = f

        def done(path):
            self.downloading.pop(key, None)
            self.lib.add_download(t, path)
            t.local = path
            self.say("Saved for offline: %s" % os.path.basename(path), 4)

        def fail(e):
            self.downloading.pop(key, None)
            self.say("Download failed: %s" % clip(str(e), 60), 5)

        self.bg(self.yt.download, t, config.music_folder(), prog, done=done, fail=fail)

    def apply_af(self):
        filters = []
        if self.eq["bass"] or self.eq["treble"]:
            filters.append("lavfi=[bass=g=%d:f=110,treble=g=%d:f=3500]" % (self.eq["bass"], self.eq["treble"]))
        if SETTINGS.get("normalize", True):
            filters.append("lavfi=[loudnorm=I=-16:TP=-1.5:LRA=11]")
        self.cmd("set_property", "af", ",".join(filters))

    def change_eq(self, which, delta):
        if which is None:
            self.eq = {"bass": 0, "treble": 0}
            self.say("Bass and treble reset")
        else:
            self.eq[which] = max(-12, min(12, self.eq[which] + delta))
            self.say("%s %+d dB" % (which.capitalize(), self.eq[which]))
        self.apply_af()

    def shuffle_up_next(self):
        rest = self.queue[self.idx + 1:]
        if len(rest) < 2:
            self.say("Not enough songs up next to shuffle")
            return
        random.shuffle(rest)
        self.queue[self.idx + 1:] = rest
        self.next_src = None
        self.refresh_prefetch()
        self.say("Shuffled %d songs up next" % len(rest))

    def cycle_repeat(self):
        self.repeat = REPEAT[(REPEAT.index(self.repeat) + 1) % 3]
        self.cmd("set_property", "loop-file", "inf" if self.repeat == "one" else "no")
        self.next_src = None
        self.refresh_prefetch()
        self.say({"off": "Repeat off", "all": "Repeating the queue", "one": "Repeating this song"}[self.repeat])

    def remove_from_queue(self, i):
        if i == self.idx or not 0 <= i < len(self.queue):
            return
        t = self.queue.pop(i)
        if i < self.idx:
            self.idx -= 1
        self.next_src = None
        self.refresh_prefetch()
        self.say("Removed “%s” from the queue" % clip(t.label(), 30))

    def move_in_queue(self, i, d):
        j = i + d
        if not (0 <= i < len(self.queue) and 0 <= j < len(self.queue)):
            return i
        q = self.queue
        q[i], q[j] = q[j], q[i]
        if self.idx in (i, j):
            self.idx = j if self.idx == i else i
        self.next_src = None
        self.refresh_prefetch()
        return j

    # ------------------------------------------------------------ control socket
    def on_control(self, cmd, arg):
        if cmd == "ping":
            return {"ok": True}
        if cmd == "status":
            t = self.track
            song, artist = t.names() if t else (None, None)
            return {"ok": True, "title": song, "artist": artist,
                    "index": self.idx + 1, "count": len(self.queue),
                    "paused": bool(self.mpv and self.mpv.props.get("pause")),
                    "position": self.mpv.position() if self.mpv else None,
                    "duration": self.mpv.props.get("duration") if self.mpv else None}
        actions = {
            "toggle": lambda: self.cmd("cycle", "pause"),
            "play": lambda: self.cmd("set_property", "pause", False),
            "pause": lambda: self.cmd("set_property", "pause", True),
            "next": self.go_next, "prev": self.go_prev, "like": self.toggle_like,
            "add": lambda: self.start_target(str(arg or ""), "end"),
            "playnow": lambda: self.start_target(str(arg or ""), "play"),
        }
        self.post(actions[cmd])
        return {"ok": True}

    def update_notification(self, force=False):
        if not self.notifier or not self.track:
            return
        paused = bool(self.mpv.props.get("pause"))
        if force or paused != self.last_pause:
            self.last_pause = paused
            song, artist = self.track.names()
            self.notifier.update(song, artist, paused)

    # ------------------------------------------------------------ keys
    def handle_key(self, k):
        if isinstance(k, tuple):  # pasted text
            text = k[1].strip()
            if self.overlay == "search":
                self.search["text"] += text.replace("\n", " ")
            elif text:
                self.start_target(text.splitlines()[0], "next")
            return
        if self.overlay == "search":
            return self.key_search(k)
        if self.overlay == "queue" and self.key_queue(k):
            return
        if self.overlay == "help" and k in ("esc", "?", "h", "enter"):
            self.overlay = None
            return
        if k == "esc":
            self.overlay = None
        elif k == " ":
            self.cmd("cycle", "pause")
        elif k == "left":
            self.cmd("seek", -5, "relative")
        elif k == "right":
            self.cmd("seek", 5, "relative")
        elif k in ("up", "+", "="):
            self.cmd("add", "volume", 5)
        elif k in ("down", "-", "_"):
            self.cmd("add", "volume", -5)
        elif k == "m":
            self.cmd("cycle", "mute")
        elif k in "0123456789" and len(k) == 1:
            self.cmd("seek", int(k) * 10, "absolute-percent")
        elif k == "n":
            self.go_next()
        elif k == "p":
            self.go_prev()
        elif k == "l":
            self.toggle_like()
        elif k == "d":
            self.download()
        elif k in ("u", "tab"):
            self.overlay = None if self.overlay == "queue" else "queue"
            self.q_sel = max(0, self.idx)
        elif k == "/":
            self.open_search(back=self.overlay)
        elif k == "r":
            self.cycle_repeat()
        elif k == "s":
            self.shuffle_up_next()
        elif k == "v":
            cur = SETTINGS.get("viz_style", "bars")
            SETTINGS["viz_style"] = STYLES[(STYLES.index(cur) + 1) % len(STYLES)] if cur in STYLES else "bars"
            self.say({"bars": "Visualizer: bars", "wave": "Visualizer: wave",
                      "off": "Visualizer off"}[SETTINGS["viz_style"]])
        elif k == "c":
            cur = self.layout()
            SETTINGS["layout"] = self.LAYOUTS[(self.LAYOUTS.index(cur) + 1) % len(self.LAYOUTS)]
            self.term.invalidate()
            self.say("Layout: " + self.LAYOUT_NAMES[SETTINGS["layout"]])
        elif k == "f":
            SETTINGS["beat_flash"] = True
            cur = self.beat_style()
            SETTINGS["beat_style"] = BEAT_STYLES[(BEAT_STYLES.index(cur) + 1) % len(BEAT_STYLES)]
            self.say({"cycle": "On beats: colour change", "glow": "On beats: soft glow",
                      "off": "On beats: nothing"}[SETTINGS["beat_style"]])
        elif k == "b":
            self.change_eq("bass", -3)
        elif k == "B":
            self.change_eq("bass", 3)
        elif k == "t":
            self.change_eq("treble", -3)
        elif k == "T":
            self.change_eq("treble", 3)
        elif k == "e":
            self.change_eq(None, 0)
        elif k in ("[", "]"):
            SETTINGS["lyrics_offset"] = round(SETTINGS.get("lyrics_offset", 0) + (0.25 if k == "]" else -0.25), 2)
            off = SETTINGS["lyrics_offset"]
            self.say("Lyrics in sync" if off == 0 else "Lyrics %.2g s %s" % (abs(off), "later" if off > 0 else "earlier"))
        elif k in ("?", "h"):
            self.overlay = None if self.overlay == "help" else "help"
        elif k in ("q", "ctrl-q"):
            self.running = False

    def key_queue(self, k):
        n = len(self.queue)
        if k == "up":
            self.q_sel = max(0, self.q_sel - 1)
        elif k == "down":
            self.q_sel = min(n - 1, self.q_sel + 1)
        elif k == "pgup":
            self.q_sel = max(0, self.q_sel - 10)
        elif k == "pgdn":
            self.q_sel = min(n - 1, self.q_sel + 10)
        elif k == "enter":
            if 0 <= self.q_sel < n:
                self.play(self.q_sel)
        elif k in ("x", "delete", "backspace"):
            self.remove_from_queue(self.q_sel)
            self.q_sel = min(self.q_sel, len(self.queue) - 1)
        elif k == "K":
            self.q_sel = self.move_in_queue(self.q_sel, -1)
        elif k == "J":
            self.q_sel = self.move_in_queue(self.q_sel, 1)
        elif k in ("esc", "u", "tab"):
            self.overlay = None
        else:
            return False
        return True

    def open_search(self, back=None):
        self.overlay = "search"
        self.search.update({"text": "", "results": None, "busy": False, "sel": 0, "last": None,
                            "back": back if back in ("queue",) else None})

    def key_search(self, k):
        s = self.search
        if k == "esc":
            self.overlay = s["back"]
        elif k == "backspace":
            s["text"] = s["text"][:-1]
        elif k == "up":
            s["sel"] = max(0, s["sel"] - 1)
        elif k == "down":
            if s["results"]:
                s["sel"] = min(len(s["results"]) - 1, s["sel"] + 1)
        elif k in ("enter", "tab"):
            mode = "next" if k == "enter" else "end"
            text = s["text"].strip()
            if s["results"] and text == s["last"]:
                t = s["results"][s["sel"]]
                self.enqueue([Track.from_dict(t.to_dict())], mode)
                self.overlay = s["back"]
            elif text and (is_url(text) or os.path.exists(os.path.expanduser(text))):
                self.start_target(text, mode)
                self.overlay = s["back"]
            elif text and k == "enter":
                s.update({"busy": True, "results": None, "sel": 0, "last": text})
                self.bg(self.yt.search, text, 8, done=lambda r, q=text: self.got_results(q, r),
                        fail=lambda e, q=text: self.got_results(q, [], e))
        elif isinstance(k, str) and len(k) == 1:
            s["text"] += k

    def got_results(self, q, results, err=None):
        s = self.search
        if s["last"] != q:
            return
        s["busy"] = False
        s["results"] = results
        s["error"] = str(err) if err else None

    # ------------------------------------------------------------ drawing
    LAYOUTS = ("stage", "sing", "split")
    LAYOUT_NAMES = {"stage": "Stage", "sing": "Sing", "split": "Split"}

    def layout(self):
        name = SETTINGS.get("layout", "stage")
        return name if name in self.LAYOUTS else "stage"

    def draw(self, cv):
        pos = self.mpv.position() or 0.0
        dur = self.mpv.props.get("duration") or (self.track.duration if self.track else 0) or 0
        if cv.h < 10 or cv.w < 32:
            self.draw_tiny(cv, pos, dur)
            return
        getattr(self, "layout_" + self.layout())(cv, pos, dur)

    # -- shared pieces
    def song_names(self):
        t = self.track
        if t is None:
            return (self.loading or "Nothing playing"), ""
        song, artist = t.names()
        if self.loading and (t.title == t.url or (t.query and not t.url)):
            return self.loading, ""
        return song, artist

    def viz_state(self, pos):
        """(levels, panel colour, bar lift) for this frame; call once per frame."""
        a = self.an.get(self.track.key()) if self.track else None
        t = pos + SETTINGS.get("viz_offset", 0)
        playing = not self.mpv.props.get("pause") and not self.loading and not self.finished
        levels = a.levels(t) if (a and playing) else None
        bg, lift = None, 0.0
        if a and playing:
            beat_t, strength = a.last_beat(t)
            bg, lift = self.fx.frame(self.beat_style(), self.theme, beat_t, strength, t, self.term_bg())
        return levels, bg, lift

    def draw_bars_area(self, cv, x, y, w, h, levels, bg, lift):
        if h < 1:
            return
        if SETTINGS.get("viz_style") == "wave":
            self.viz.draw_wave(cv, x, y, w, h, levels, self.theme, bg, lift)
        else:
            self.viz.draw_bars(cv, x, y, w, h, levels, self.theme, bg, lift)

    def draw_tiny(self, cv, pos, dur):
        th = self.theme
        song, _ = self.song_names()
        cv.put(1, 0, clip(song, cv.w - 2), (th.text, None, BOLD))
        self.draw_progress(cv, 1, 1, cv.w - 2, pos, dur)
        if self.lyrics and self.lyrics.synced and cv.h > 3:
            i = self.lyrics.index_at(pos + SETTINGS.get("lyrics_offset", 0))
            if i >= 0:
                cv.center(0, 3, cv.w, self.lyrics.lines[i][1], (th.text, None, 0))

    def draw_title(self, cv, x, y, w, centered=False):
        """Song (bold) with a heart if liked, artist under it. Returns rows used."""
        th = self.theme
        song, artist = self.song_names()
        liked = self.track is not None and self.lib.is_liked(self.track)
        song = clip(song, w - (3 if liked else 0))
        sx = x + max(0, (w - swidth(song) - (3 if liked else 0)) // 2) if centered else x
        end = cv.put(sx, y, song, (th.text, None, BOLD))
        if liked:
            cv.put(end + 2, y, "♥", (th.accent, None, 0))
        sub = artist or ("Local file" if self.track and self.track.local else "")
        if centered:
            cv.center(x, y + 1, w, sub, (th.muted, None, 0))
        else:
            cv.put(x, y + 1, clip(sub, w), (th.muted, None, 0))
        return 2

    def draw_progress(self, cv, x, y, w, pos, dur, times=True):
        th = self.theme
        paused = self.mpv.props.get("pause")
        icon = "❚❚" if paused else "▶"
        if self.loading:
            cv.put(x, y, icon, (th.faint, None, 0))
            cv.put(x + 3, y, clip(self.loading, max(0, w - 3)), (th.muted, None, 0))
            return
        label = ("%s / %s" % (fmt_time(pos), fmt_time(dur)) if dur else fmt_time(pos)) if times else ""
        bar_w = w - 3 - (len(label) + 2 if label else 0)
        cv.put(x, y, icon, (th.accent, None, 0))
        if bar_w >= 6:
            f = min(int(bar_w * min(1.0, pos / dur)) if dur else 0, bar_w - 1)
            bx = x + 3
            cv.put(bx, y, "━" * f, (th.accent, None, 0))
            cv.put(bx + f, y, "●", (th.text, None, 0))
            cv.put(bx + f + 1, y, "─" * (bar_w - f - 1), (th.rail, None, 0))
            if label:
                cv.put(bx + bar_w + 2, y, label, (th.muted, None, 0))
        elif label:
            cv.put(x + 3, y, label, (th.muted, None, 0))

    def status_text(self):
        """Toast if one is showing (returns (text, True)), else the status items."""
        if self.toast and self.toast[1] > time.monotonic():
            return self.toast[0], True
        p = self.mpv.props
        items = ["muted" if p.get("mute") else "vol %d" % int(p.get("volume") or 0)]
        if self.repeat != "off":
            items.append("repeat " + self.repeat)
        if self.eq["bass"]:
            items.append("bass %+d" % self.eq["bass"])
        if self.eq["treble"]:
            items.append("treble %+d" % self.eq["treble"])
        sp = p.get("speed") or 1
        if abs(sp - 1) > 0.01:
            items.append("%.2g×" % sp)
        if self.track and self.track.key() in self.downloading:
            items.append("saving %d%%" % int(self.downloading[self.track.key()] * 100))
        elif self.track and self.track.local:
            items.append("offline")
        return "   ".join(items), False

    def draw_status(self, cv, x, y, w, centered=False):
        th = self.theme
        text, toast = self.status_text()
        st = (th.accent if toast else th.muted, None, 0)
        if centered:
            cv.center(x, y, w, text, st)
        else:
            cv.put(x, y, clip(text, w), st)

    def draw_footer(self, cv, x, y, w, extra=""):
        """'Next  Song  Artist' on the left, '? keys' on the right."""
        th = self.theme
        right = (extra + "    " if extra else "") + "? keys"
        cv.right(x, y, w, right, (th.faint, None, 0))
        room = w - swidth(right) - 4
        j = self.next_index() if self.track else None
        if room < 12:
            return
        if j is None:
            if SETTINGS.get("autoplay", True) and self.repeat == "off" and self.track:
                cv.put(x, y, clip("Next  something similar, picked when this ends", room), (th.faint, None, 0))
            return
        song, artist = self.queue[j].names()
        end = cv.put(x, y, "Next  ", (th.muted, None, 0))
        end = cv.put(end, y, clip(song, max(4, room - 6)), (th.near, None, 0))
        if artist and end + 4 < x + room:
            cv.put(end + 2, y, clip(artist, x + room - end - 2), (th.faint, None, 0))

    def draw_body(self, cv, x, y, w, h, pos, **kw):
        if self.overlay == "help":
            self.draw_help(cv, x, y, w, h)
        elif self.overlay == "queue":
            self.draw_queue(cv, x, y, w, h)
        elif self.overlay == "search":
            self.draw_search(cv, x, y, w, h)
        else:
            self.draw_lyrics(cv, x, y, w, h, pos, **kw)

    # -- pieces the layouts share
    def colours(self, bg):
        """(text, near, muted, faint) for the terminal's background or a beat colour."""
        th = self.theme
        if not bg:
            return th.text, th.near, th.muted, th.faint
        white = (255, 255, 255)
        return white, mix(bg, white, 0.80), mix(bg, white, 0.62), mix(bg, white, 0.42)

    def big_title(self, cv, x, y, w, h, bg=None, centered=False, lines=2, scales=(2, 1)):
        """Song name in big letters when it fits, else bold text. Returns rows used."""
        song, _ = self.song_names()
        fg = self.colours(bg)[0]
        for scale in (scales if SETTINGS.get("big_text", True) else ()):
            rows = letters.rows_for(scale)
            out = letters.wrap(song, w, scale)
            most = 1 if (scale == 2 and 1 in scales) else lines
            if out and len(out) <= most and len(out) * (rows + 1) - 1 <= h:
                for i, line in enumerate(out):
                    lx = x + (w - letters.width(line, scale)) // 2 if centered else x
                    letters.draw(cv, lx, y + i * (rows + 1), line, fg, bg, scale)
                return len(out) * (rows + 1) - 1
        if centered:
            cv.center(x, y, w, song, (fg, bg, BOLD))
        else:
            cv.put(x, y, clip(song, w), (fg, bg, BOLD))
        return 1

    def meta(self, cv, x, y, w, pos, dur, bg=None, centered=False):
        """Artist (and a heart if liked) on the left, time on the right."""
        th = self.theme
        _, near, muted, _ = self.colours(bg)
        _, artist = self.song_names()
        liked = self.track is not None and self.lib.is_liked(self.track)
        times = self.loading or (("%s / %s" % (fmt_time(pos), fmt_time(dur))) if dur else fmt_time(pos))
        who = (artist or ("Local file" if self.track and self.track.local else "")) + ("  ♥" if liked else "")
        who_c = near if bg else th.accent
        if centered:
            line = (who + "     " + times).strip()
            sx = x + max(0, (w - swidth(line)) // 2)
            end = cv.put(sx, y, clip(who, w), (who_c, bg, 0)) if who else sx
            cv.put(end + (5 if who else 0), y, times, (muted, bg, 0))
            return
        cv.right(x, y, w, times, (muted, bg, 0))
        if who:
            cv.put(x, y, clip(who, w - swidth(times) - 3), (who_c, bg, 0))

    def rail(self, cv, x, y, w, pos, dur, bg=None):
        th = self.theme
        done = (255, 255, 255) if bg else th.accent
        rest = mix(bg, (255, 255, 255), 0.22) if bg else th.rail
        f = min(int(w * min(1.0, pos / dur)) if dur else 0, w)
        cv.put(x, y, "━" * f, (done, bg, 0))
        cv.put(x + f, y, "─" * (w - f), (rest, bg, 0))

    def footer(self, cv, pad, y, w):
        th = self.theme
        text, toast = self.status_text()
        if toast:
            cv.put(pad, y, clip(text, w), (th.accent, None, 0))
        else:
            self.draw_footer(cv, pad, y, w, extra=text)

    def lyric_index(self, pos, n):
        if self.lyrics.synced:
            return self.lyrics.index_at(pos + SETTINGS.get("lyrics_offset", 0))
        dur = self.mpv.props.get("duration") or (self.track.duration if self.track else 0) or 0
        frac = (pos - 0.06 * dur) / (0.88 * dur) if dur else 0.0
        return int(max(0.0, min(0.999, frac)) * n)

    def big_lyric(self, cv, x, y, w, h, pos, bg=None, scales=(1,), max_lines=3, before=1, after=1,
                  align="center"):
        """The line being sung in big letters, with a few lines before and after it in normal text."""
        text_c, near, muted, faint = self.colours(bg)
        if not self.lyrics or self.lyrics_state != "ok":
            self.draw_lyrics(cv, x, y, w, h, pos, bg=bg, anchor=0.5, span=0, align=align)
            return
        lines = [t.strip() for _, t in self.lyrics.lines]
        cur = self.lyric_index(pos, len(lines))
        line = lines[cur] if 0 <= cur < len(lines) else ""
        words = line.replace("♪", "").strip()
        sung = any(c.isalnum() for c in words)
        extra = before + after + (2 if before else 0) + (2 if after else 0)

        def put(yy, text, style):
            if align == "center":
                cv.center(x, yy, w, text, style)
            else:
                cv.put(x, yy, clip(text, w), style)

        block = None
        if sung and SETTINGS.get("big_text", True):
            for scale in scales:
                rows = letters.rows_for(scale)
                out = letters.wrap(words, w, scale, "lyric")
                if out and len(out) <= max_lines and len(out) * (rows + 1) - 1 + min(extra, 2) <= h:
                    block = (out, scale, rows, len(out) * (rows + 1) - 1)
                    break
        if block is None:
            body = wrap(words, min(w, 76))[:3] if sung else ["♪"]
            block = (body, 0, 1, len(body))
        out, scale, rows, total = block
        top = y + max(0, (h - total) // 2) if align == "center" else y + max(min(h - total, before + 1), int((h - total) * 0.38))
        for i, l in enumerate(out):
            if scale:
                lx = x + (w - letters.width(l, scale, "lyric")) // 2 if align == "center" else x
                letters.draw(cv, lx, top + i * (rows + 1), l, text_c, bg, scale, family="lyric")
            else:
                put(top + i, l, (text_c if sung else near, bg, BOLD if sung else 0))
        styles = [(near, bg, 0), (muted, bg, 0), (faint, bg, 0)]
        yy = top - 2 if scale else top - 1
        for k in range(1, before + 1):
            if cur - k < 0 or yy < y:
                break
            put(yy, lines[cur - k] or "♪", (muted if (k == 1 and before > 1) else faint, bg, 0))
            yy -= 1
        yy = top + total + (1 if scale else 0)
        for k in range(1, after + 1):
            j = cur + k
            if j >= len(lines) or yy >= y + h:
                break
            put(yy, lines[j] or "♪", styles[min(k - 1, 2)])
            yy += 1

    # -- the three layouts
    def layout_stage(self, cv, pos, dur):
        """The whole screen changes colour on every kick; title up top, bars along the floor."""
        W, H = cv.w, cv.h
        pad = 2 if W < 60 else 4
        viz = SETTINGS.get("viz_style", "bars") != "off"
        levels, bg, lift = self.viz_state(pos) if viz else (None, None, 0.0)
        if bg:
            cv.fill_bg(0, 0, W, H - 1, bg)
        top = 1 if H >= 20 else 0
        big = W >= 100 and H >= 34
        rows = self.big_title(cv, pad, top, W - 2 * pad, 11 if big else 7, bg,
                              scales=(2, 1) if big else (1,), lines=1 if big else 2)
        y = top + rows + 1
        self.meta(cv, pad, y, W - 2 * pad, pos, dur, bg)
        self.rail(cv, pad, y + 1, W - 2 * pad, pos, dur, bg)
        body_y = y + 3
        bars_h = int((H - 1 - body_y) * (0.5 if (H >= 24 and W >= 60) else 0.4)) if viz else 0
        bars_y = H - 1 - bars_h
        body_h = bars_y - body_y - 1
        cw = min(W - 2 * pad, 110)
        if self.overlay:
            self.draw_body(cv, (W - cw) // 2, body_y, cw, body_h, pos)
        else:
            self.big_lyric(cv, (W - cw) // 2, body_y, cw, body_h, pos, bg, scales=(1,), max_lines=2 if W >= 100 else 3)
        if viz:
            self.draw_bars_area(cv, 0, bars_y, W, bars_h, levels, bg, lift)
        self.footer(cv, pad, H - 1, W - 2 * pad)

    def layout_sing(self, cv, pos, dur):
        """The line being sung, as big as the screen allows; the bars keep time underneath."""
        W, H = cv.w, cv.h
        pad = 2 if W < 60 else 4
        top = 1 if H >= 20 else 0
        th = self.theme
        song, artist = self.song_names()
        times = self.loading or (("%s / %s" % (fmt_time(pos), fmt_time(dur))) if dur else fmt_time(pos))
        room = W - 2 * pad - swidth(times) - 4
        cv.right(pad, top, W - 2 * pad, times, (th.muted, None, 0))
        end = cv.put(pad, top, clip(song, room), (th.text, None, BOLD))
        if artist and end + 4 < pad + room:
            cv.put(end + 3, top, clip(artist, pad + room - end - 3), (th.accent, None, 0))
        self.rail(cv, pad, top + 1, W - 2 * pad, pos, dur)
        viz = SETTINGS.get("viz_style", "bars") != "off"
        band_h = max(5, min(12, int(H * 0.26))) if viz else 0
        band_y = H - 1 - band_h
        body_y, body_h = top + 3, band_y - top - 4
        cw = W - 2 * pad
        if self.overlay:
            cw = min(cw, 110)
            self.draw_body(cv, (W - cw) // 2, body_y, cw, body_h, pos)
        else:
            self.big_lyric(cv, pad, body_y, cw, body_h, pos, before=2, after=3)
        if band_h:
            levels, bg, lift = self.viz_state(pos)
            if bg:
                cv.fill_bg(0, band_y, W, band_h, bg)
            self.draw_bars_area(cv, 0, band_y, W, band_h, levels, bg, lift)
        self.footer(cv, pad, H - 1, W - 2 * pad)

    def layout_split(self, cv, pos, dur):
        """Words on one side, the beat on the other (stacked on narrow screens)."""
        W, H = cv.w, cv.h
        pad = 2 if W < 60 else 4
        top = 1 if H >= 20 else 0
        viz = SETTINGS.get("viz_style", "bars") != "off"
        levels, bg, lift = self.viz_state(pos) if viz else (None, None, 0.0)
        if W >= 100 and H >= 18:
            lw = int(W * 0.46) if viz else W
            tw = lw - 2 * pad
            rows = self.big_title(cv, pad, top, tw, 11, scales=(2, 1) if H >= 30 else (1,), lines=2)
            y = top + rows + 1
            self.meta(cv, pad, y, tw, pos, dur)
            self.rail(cv, pad, y + 1, tw, pos, dur)
            body_y = y + 3
            if self.overlay:
                self.draw_body(cv, pad, body_y, tw, H - 2 - body_y, pos)
            else:
                self.big_lyric(cv, pad, body_y, tw, H - 2 - body_y, pos, scales=(1,), max_lines=3,
                               before=2, after=4, align="left")
            if viz:
                if bg:
                    cv.fill_bg(lw, 0, W - lw, H - 1, bg)
                self.draw_bars_area(cv, lw + 2, 2, W - lw - 4, H - 3, levels, bg, lift)
        else:
            tw = W - 2 * pad
            rows = self.big_title(cv, pad, top, tw, 7, scales=(1,), lines=2)
            y = top + rows + 1
            self.meta(cv, pad, y, tw, pos, dur)
            self.rail(cv, pad, y + 1, tw, pos, dur)
            py = y + 3
            ph = max(4, int((H - 1 - py) * 0.36)) if viz else 0
            if viz:
                if bg:
                    cv.fill_bg(0, py, W, ph, bg)
                self.draw_bars_area(cv, 0, py + 1, W, ph - 1, levels, bg, lift)
            body_y = py + ph + 1
            if self.overlay:
                self.draw_body(cv, pad, body_y, tw, H - 2 - body_y, pos)
            else:
                self.big_lyric(cv, pad, body_y, tw, H - 2 - body_y, pos, scales=(1,), max_lines=3,
                               before=1, after=3, align="left")
        self.footer(cv, pad, H - 1, W - 2 * pad)

    def current_lines(self, pos):
        if self.lyrics_state in ("loading", "idle"):
            return ("…" if not self.loading else ""), ""
        if self.lyrics_state == "none" or not self.lyrics:
            return "No lyrics for this one, just vibes", ""
        if self.lyrics_state == "error":
            return "Couldn't reach the lyrics service", ""
        lines = [t.strip() or "♪" for _, t in self.lyrics.lines]
        if self.lyrics.synced:
            cur = self.lyrics.index_at(pos + SETTINGS.get("lyrics_offset", 0))
        else:
            dur = self.mpv.props.get("duration") or 0
            frac = (pos - 0.06 * dur) / (0.88 * dur) if dur else 0.0
            cur = int(max(0.0, min(0.999, frac)) * len(lines))
        if cur < 0:
            return "♪", lines[0] if lines else ""
        return lines[cur], (lines[cur + 1] if cur + 1 < len(lines) else "")

    def _lyric_rows(self, width):
        key = (id(self.lyrics), width)
        if self._wrapped[0] != key:
            blocks = []
            for _, text in self.lyrics.lines:
                text = text.strip() or "♪"
                blocks.append(wrap(text, width))
            self._wrapped = (key, blocks, None)
        return self._wrapped[1]

    def draw_lyrics(self, cv, x, y, w, h, pos, bg=None, anchor=0.42, span=None, note=True, align="center"):
        """Lyrics around the current line. span limits how many lines either side are shown."""
        th = self.theme
        if h < 1 or w < 8:
            return
        if bg:
            white = (255, 255, 255)
            styles = [(white, bg, BOLD), (mix(bg, white, 0.74), bg, 0), (mix(bg, white, 0.52), bg, 0),
                      (mix(bg, white, 0.34), bg, 0)]
        else:
            styles = [(th.text, None, BOLD), (th.near, None, 0), (th.muted, None, 0), (th.faint, None, 0)]
        quiet = styles[3]
        put = cv.center if align == "center" else (lambda px, py, pw, t, st: cv.put(px, py, clip(t, pw), st))
        mid = y + max(0, min(h - 1, int(h * anchor)))
        if self.lyrics_state in ("loading", "idle") and self.track:
            if not self.loading:
                put(x, mid, w, "Looking for lyrics…", quiet)
            return
        if self.lyrics_state == "none":
            put(x, mid, w, "No lyrics for this one", quiet)
            return
        if self.lyrics_state == "error":
            put(x, mid, w, "Couldn't reach the lyrics service", quiet)
            return
        if not self.lyrics:
            return
        blocks = self._lyric_rows(max(8, w - 4))
        if self.lyrics.synced:
            cur = self.lyrics.index_at(pos + SETTINGS.get("lyrics_offset", 0))
        else:
            # no timestamps: move through the lines at the song's pace, without claiming precision
            dur = self.mpv.props.get("duration") or (self.track.duration if self.track else 0) or 0
            frac = (pos - 0.06 * dur) / (0.88 * dur) if dur else 0.0
            cur = int(max(0.0, min(0.999, frac)) * len(blocks))
            styles = [(styles[0][0], bg, 0)] + styles[1:]
            if note and h > 6:
                put(x, y, w, "Lyrics timing is estimated", quiet)
                y, h = y + 2, h - 2
                mid = max(mid, y)
        anchor_i = max(0, cur)
        rows_out = {}
        yy = mid
        for i in range(anchor_i, len(blocks)):
            d = abs(i - cur) if cur >= 0 else i + 1
            if span is not None and d > span:
                break
            for r in blocks[i]:
                if yy >= y + h:
                    break
                rows_out[yy] = (r, styles[min(d, 3)])
                yy += 1
            if yy >= y + h:
                break
        yy = mid - 1
        for i in range(anchor_i - 1, -1, -1):
            d = cur - i
            if span is not None and d > span:
                break
            for r in reversed(blocks[i]):
                if yy < y:
                    break
                rows_out[yy] = (r, styles[min(d, 3)])
                yy -= 1
            if yy < y:
                break
        for ry, (r, st) in rows_out.items():
            if align == "left":
                cv.put(x, ry, clip(r, w), st)
            else:
                cv.center(x, ry, w, r, st)

    def beat_style(self):
        if not SETTINGS.get("beat_flash", True):
            return "off"
        style = SETTINGS.get("beat_style", "cycle")
        return style if style in BEAT_STYLES else "cycle"

    def term_bg(self):
        custom = SETTINGS.get("terminal_bg")
        if custom:
            try:
                c = custom.lstrip("#")
                return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))
            except (ValueError, IndexError):
                pass
        return self.term.bg if self.term else None

    def draw_help(self, cv, x, y, w, h):
        th = self.theme
        cv.put(x, y, "Keys", (th.text, None, BOLD))
        key_w = max(len(k) for k, _ in HELP) + 3
        cols = 2 if w >= 2 * (key_w + 30) + 4 else 1
        per = (len(HELP) + cols - 1) // cols
        col_w = w // cols
        for i, (k, desc) in enumerate(HELP):
            c, r = divmod(i, per)
            if 2 + r >= h:
                continue
            cx = x + c * col_w
            cv.put(cx, y + 2 + r, k, (th.accent, None, 0))
            cv.put(cx + key_w, y + 2 + r, clip(desc, col_w - key_w - 2), (th.near, None, 0))

    def draw_queue(self, cv, x, y, w, h):
        th = self.theme
        n = len(self.queue)
        cv.put(x, y, "Queue", (th.text, None, BOLD))
        cv.right(x, y, w, "1 song" if n == 1 else "%d songs" % n, (th.muted, None, 0))
        hint = "enter play   x remove   J K move   / search   esc close"
        list_h = h - 4
        if list_h < 1:
            return
        self.q_sel = max(0, min(self.q_sel, n - 1))
        if self.q_sel < self.q_top:
            self.q_top = self.q_sel
        if self.q_sel >= self.q_top + list_h:
            self.q_top = self.q_sel - list_h + 1
        for r in range(list_h):
            i = self.q_top + r
            if i >= n:
                break
            t = self.queue[i]
            yy = y + 2 + r
            sel = i == self.q_sel
            mark = "▶" if i == self.idx else "%d" % (i + 1)
            fg = th.accent if i == self.idx else (th.text if sel else (th.faint if i < self.idx else th.near))
            bg = th.rail if sel else None
            if sel:
                cv.put(x, yy, " " * w, (None, bg, 0))
            cv.put(x + 1, yy, mark.rjust(3), (th.accent if i == self.idx else th.muted, bg, 0))
            tag = "autoplay" if t.origin == "autoplay" else ""
            dur = fmt_time(t.duration) if t.duration else ""
            right = ("%s  %s" % (tag, dur)).strip()
            song, artist = t.names()
            room = w - 8 - len(right)
            end = cv.put(x + 6, yy, clip(song, room), (fg, bg, BOLD if i == self.idx else 0))
            if artist and end + 4 < x + 6 + room:
                cv.put(end + 2, yy, clip(artist, x + 6 + room - end - 2), (th.faint, bg, 0))
            if right:
                cv.right(x, yy, w - 1, right, (th.faint, bg, 0))
        cv.put(x, y + h - 1, clip(hint, w), (th.faint, None, 0))

    def draw_search(self, cv, x, y, w, h):
        th = self.theme
        s = self.search
        cv.put(x, y, "Search", (th.text, None, BOLD))
        field = s["text"]
        fx = x + 8
        shown = field[-max(1, w - 10):]
        end = cv.put(fx, y, shown, (th.text, None, 0))
        cv.put(end, y, "▏", (th.accent, None, 0))
        if not field:
            cv.put(end + 1, y, clip("song, artist or link", w - 11), (th.faint, None, 0))
        if s["busy"]:
            cv.put(x, y + 2, "Searching YouTube…", (th.muted, None, 0))
        elif s["results"] is not None:
            res = s["results"]
            if not res:
                msg = "No results" if not s.get("error") else "Search failed: %s" % s["error"]
                cv.put(x, y + 2, clip(msg, w), (th.muted, None, 0))
            for i, t in enumerate(res[: max(0, h - 4)]):
                yy = y + 2 + i
                sel = i == s["sel"]
                bg = th.rail if sel else None
                if sel:
                    cv.put(x, yy, " " * w, (None, bg, 0))
                dur = fmt_time(t.duration) if t.duration else ""
                room = w - 4 - len(dur)
                song, artist = t.names()
                end = cv.put(x + 1, yy, clip(song, room), (th.text if sel else th.near, bg, 0))
                if artist and end + 4 < x + 1 + room:
                    cv.put(end + 3, yy, clip(artist, x + 1 + room - end - 3), (th.muted, bg, 0))
                cv.right(x, yy, w - 1, dur, (th.faint, bg, 0))
        hint = ("enter play next   tab add to end   esc back" if s["results"]
                else "type and press enter   esc back")
        if h >= 3:
            cv.put(x, y + h - 1, clip(hint, w), (th.faint, None, 0))

    # ------------------------------------------------------------ main loop
    def run(self):
        if IS_TERMUX:
            from .termux import Notifier, setup_audio
            setup_audio()
            self.notifier = Notifier()
        self.mpv = Mpv()
        self.apply_af()
        try:
            self.ctl = ControlServer(self.on_control)
        except OSError:
            self.ctl = None
        try:
            self.start_target(self.target, "play")
            self.loop()
        finally:
            self.shutdown()

    def loop(self):
        with Terminal(SETTINGS.get("color", "auto")) as term:
            self.term = term
            last_size = None
            try:
                while self.running:
                    frame_start = time.monotonic()
                    self.pump()
                    if not self.mpv.alive:
                        raise MpvError("mpv stopped unexpectedly")
                    size = term.size()
                    if size != last_size:
                        last_size = size
                        term.invalidate()
                    cv = Canvas(*size)
                    self.draw(cv)
                    term.present(cv)
                    busy = SETTINGS.get("viz_style") != "off" and not self.mpv.props.get("pause")
                    fps = max(5, min(60, int(SETTINGS.get("fps", 30)))) if busy else 8
                    wait = max(0.0, 1.0 / fps - (time.monotonic() - frame_start))
                    for k in term.read_keys(wait):
                        self.handle_key(k)
                        if not self.running:
                            break
            except KeyboardInterrupt:
                pass

    def pump(self):
        while True:
            try:
                fn = self.posted.get_nowait()
            except _queue.Empty:
                break
            fn()
        while True:
            try:
                ev = self.mpv.events.get_nowait()
            except _queue.Empty:
                break
            name = ev.get("event")
            if name == "file-loaded":
                self.on_file_loaded()
            elif name == "end-file" and ev.get("reason") == "error":
                self.on_play_error(ev)
        if self.mpv.props.get("idle-active") and not self.loading:
            self.on_idle()
        self.tick_viz_source()
        self.update_notification()

    def on_play_error(self, ev):
        log("play error", ev)
        t = self.queue[self.idx] if 0 <= self.idx < len(self.queue) else None
        if not t:
            return
        if self.expect_path is None and self.next_src:
            # the prefetched song failed; mpv moves on by itself
            self.next_src = None
        if not t.local and not getattr(t, "_retried", False):
            t._retried = True
            t.stream = ""
            self.play(self.idx)
            return
        self.say("Couldn't play “%s”, skipping" % clip(t.label(), 30), 4)
        self.loading = None
        self.expect_path = None
        j = self.next_index()
        if j is not None and j != self.idx:
            self.play(j)
        else:
            self.finished = True

    def shutdown(self):
        if getattr(self, "_shut", False):
            return
        self._shut = True
        if self.mpv:
            vol = self.mpv.props.get("volume")
            if vol:
                SETTINGS["volume"] = int(vol)
            self.mpv.quit()
        self.an.cancel()
        if self.notifier:
            self.notifier.remove()
        if self.ctl:
            self.ctl.close()
        config.save()
        self.pool.shutdown(wait=False, cancel_futures=True)


def _remove_when_done(analysis, path):
    """The cached copy is only needed while it's being analysed."""
    if analysis is None:
        return
    for _ in range(600):
        if analysis.done:
            break
        time.sleep(0.5)
    try:
        os.remove(path)
    except OSError:
        pass
