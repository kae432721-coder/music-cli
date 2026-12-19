"""Audio analysis for the visualizer.

ffmpeg decodes the song (a local file, mpv's cached copy, or the stream) to
mono PCM. We turn it into a compact table of band levels plus beat times,
streaming chunk by chunk so the visualizer starts within a second. The
picture is then looked up by mpv's playback time, so it's in sync on every
OS without capturing system audio.
"""

import bisect
import shutil
import subprocess
import threading

from .config import IS_WINDOWS

try:
    import numpy as np
except ImportError:  # the visualizer is optional
    np = None

SR = 22050
N = 2048
HOP = 512
FPS = SR / HOP
BANDS = 64
F_LO, F_HI = 40.0, 10500.0


def available():
    return np is not None and shutil.which("ffmpeg") is not None


class Analysis:
    def __init__(self):
        self.chunks = []          # list of float16 arrays [frames, BANDS] in dB
        self.frames = 0
        self.beats = []           # seconds
        self.strengths = []       # 0..1, how hard each beat hits
        self.floor, self.ceil = -60.0, -10.0
        self.bfloor = self.bceil = None   # per-band range, so every bar moves
        self.done = False
        self.failed = False
        self._stack = None

    def _table(self):
        if self._stack is None or len(self._stack) != self.frames:
            if not self.chunks:
                return None
            self._stack = np.concatenate(self.chunks).astype(np.float32)
        return self._stack

    def levels(self, t):
        """Band levels 0..1 at time t, or None if not analysed that far yet."""
        tab = self._table()
        if tab is None:
            return None
        pos = t * FPS
        i = int(pos)
        if i < 0 or i + 1 >= len(tab):
            return None
        f = pos - i
        db = tab[i] * (1 - f) + tab[i + 1] * f
        v = (db - self.floor) / max(1.0, self.ceil - self.floor)
        if self.bfloor is not None:
            vb = (db - self.bfloor) / np.maximum(4.0, self.bceil - self.bfloor)
            v = 0.4 * v + 0.6 * vb
        return np.clip(v, 0.0, 1.0) ** 1.35

    def last_beat(self, t):
        """(time, strength) of the latest beat at or before t, or (None, 0)."""
        i = bisect.bisect_right(self.beats, t) - 1
        return (self.beats[i], self.strengths[i]) if i >= 0 else (None, 0.0)


def _band_matrix():
    freqs = np.fft.rfftfreq(N, 1.0 / SR)
    edges = np.geomspace(F_LO, F_HI, BANDS + 1)
    m = np.zeros((len(freqs), BANDS), dtype=np.float32)
    for b in range(BANDS):
        idx = np.where((freqs >= edges[b]) & (freqs < edges[b + 1]))[0]
        if len(idx) == 0:  # narrow low bands: take the closest bin
            idx = [int(np.argmin(np.abs(freqs - np.sqrt(edges[b] * edges[b + 1]))))]
        m[idx, b] = 1.0 / len(idx)
    centres = np.sqrt(edges[:-1] * edges[1:])
    tilt = (1.5 * np.log2(centres / 1000.0)).astype(np.float32)  # gentle pink-noise tilt
    bass = (freqs >= 35) & (freqs <= 150)
    return m, tilt, bass


class Analyzer:
    """Analyses one song at a time in a background thread; keeps a few recent ones."""

    def __init__(self):
        self.results = {}
        self.order = []
        self.lock = threading.Lock()
        self._proc = None
        self._current = None
        if np is not None:
            self.m, self.tilt, self.bass = _band_matrix()
            self.win = np.hanning(N).astype(np.float32)

    def get(self, key):
        return self.results.get(key)

    def start(self, key, source, headers=None):
        if np is None or not shutil.which("ffmpeg"):
            return None
        with self.lock:
            if key in self.results and not self.results[key].failed:
                return self.results[key]
            self.cancel()
            a = Analysis()
            self.results[key] = a
            self.order.append(key)
            while len(self.order) > 4:
                self.results.pop(self.order.pop(0), None)
            self._current = key
        threading.Thread(target=self._run, args=(key, a, source), daemon=True).start()
        return a

    def cancel(self):
        p = self._proc
        if p and p.poll() is None:
            try:
                p.kill()
            except OSError:
                pass

    def _run(self, key, a, source):
        cmd = [shutil.which("ffmpeg"), "-nostdin", "-v", "error"]
        if source.startswith(("http://", "https://")):
            cmd += ["-reconnect", "1", "-reconnect_streamed", "1"]
        cmd += ["-i", source, "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"]
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 stdin=subprocess.DEVNULL,
                                 creationflags=0x08000000 if IS_WINDOWS else 0)
        except OSError:
            a.failed = a.done = True
            return
        self._proc = p
        chunk = 256                                   # frames per step (~6 s)
        buf = np.zeros(N // 2, dtype=np.float32)      # centre frame 0 on t = 0
        recent = []
        recent_bands = []
        prev_bass = None
        o_mean, o_var = 0.0, 0.05
        last_beat = -1.0
        done_frames = 0
        try:
            while True:
                raw = p.stdout.read(chunk * HOP * 2)
                eof = not raw
                if raw:
                    x = np.frombuffer(raw[: len(raw) // 2 * 2], dtype="<i2")
                    buf = np.concatenate([buf, x.astype(np.float32) / 32768.0])
                else:
                    buf = np.concatenate([buf, np.zeros(N // 2, dtype=np.float32)])
                n_fr = 1 + (len(buf) - N) // HOP if len(buf) >= N else 0
                if n_fr <= 0 or (not eof and n_fr < chunk):
                    if eof:
                        break
                    continue
                idx = np.arange(N)[None, :] + HOP * np.arange(n_fr)[:, None]
                power = np.abs(np.fft.rfft(buf[idx] * self.win, axis=1)) ** 2
                db = 10.0 * np.log10(power @ self.m + 1e-10) + self.tilt
                a.chunks.append(db.astype(np.float16))
                a.frames += n_fr
                recent.append(db[:, 4:BANDS - 4].ravel()[::7])
                recent_bands.append(db[::2])
                if len(recent) <= 6 or len(recent) % 4 == 0 or eof:
                    sample = np.concatenate(recent[-40:])
                    a.floor = float(np.percentile(sample, 18))
                    a.ceil = float(np.percentile(sample, 99.6)) + 1.5
                    bands_sample = np.concatenate(recent_bands[-40:])
                    a.bfloor = np.percentile(bands_sample, 20, axis=0).astype(np.float32)
                    a.bceil = (np.percentile(bands_sample, 99.0, axis=0) + 1.0).astype(np.float32)
                # beats: sharp rises in bass energy, against a running average
                bass = np.log10(power[:, self.bass].sum(axis=1) + 1e-9)
                for k in range(n_fr):
                    b = float(bass[k])
                    if prev_bass is None:
                        prev_bass = b
                        continue
                    onset = max(0.0, b - prev_bass)
                    prev_bass = 0.55 * prev_bass + 0.45 * b
                    t = (done_frames + k) / FPS
                    thr = o_mean + 2.0 * o_var ** 0.5
                    if onset > thr and onset > 0.15 and t - last_beat > 0.28:
                        a.strengths.append(min(1.0, max(0.35, onset / (1.8 * max(thr, 0.15)))))
                        a.beats.append(t)
                        last_beat = t
                    o_mean += 0.02 * (onset - o_mean)
                    o_var += 0.02 * ((onset - o_mean) ** 2 - o_var)
                done_frames += n_fr
                buf = buf[n_fr * HOP:]
                if eof:
                    break
        except (OSError, ValueError):
            a.failed = True
        finally:
            try:
                p.stdout.close()
            except OSError:
                pass
            p.wait()
        if a.frames == 0:
            a.failed = True
        a.done = True
