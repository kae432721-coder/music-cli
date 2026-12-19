"""Synced lyrics from lrclib.net, with plain-lyrics fallback and a disk cache."""

import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from . import __version__
from .config import CACHE, SETTINGS
from .roman import romanize

API = "https://lrclib.net/api/"
UA = "music-cli/%s (https://github.com/kae432721-coder/music-cli)" % __version__
RETRY_MISSING = 3 * 86400  # look again for songs that had no lyrics after 3 days

_NOISE = re.compile(
    r"\b(official|lyrics?|lyrical|animated|video|audio|full|song|songs|hd|4k|hq|visuali[sz]er|"
    r"new|latest|punjabi|hindi|bollywood|music|mv|m/v|remastered|remaster|explicit|clean|"
    r"version|out now|20\d\d)\b", re.I)


class Lyrics:
    def __init__(self, lines, synced):
        self.lines = lines        # synced: [(seconds, text)]; plain: [(None, text)]
        self.synced = synced

    def index_at(self, t):
        if not self.synced or not self.lines:
            return -1
        lo, hi = 0, len(self.lines) - 1
        if t < self.lines[0][0]:
            return -1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.lines[mid][0] <= t:
                lo = mid
            else:
                hi = mid - 1
        return lo


def clean_title(title):
    t = re.sub(r"[\(\[\{【].*?[\)\]\}】]", " ", title or "")
    t = t.split("|")[0]
    t = re.split(r"\s(?:ft\.?|feat\.?|featuring|prod\.?)\s", t, flags=re.I)[0]
    t = _NOISE.sub(" ", t)
    t = re.sub(r"[\"“”'‘’#@:]", " ", t)
    t = re.sub(r"\s+-\s*$", "", t)
    return re.sub(r"\s+", " ", t).strip(" -–")


def parse_lrc(text):
    out, offset = [], 0.0
    for raw in (text or "").splitlines():
        m = re.match(r"\[offset:\s*([+-]?\d+)\]", raw.strip(), re.I)
        if m:
            offset = int(m.group(1)) / 1000.0
            continue
        stamps = re.findall(r"\[(\d+):(\d+(?:[.:]\d+)?)\]", raw)
        if not stamps:
            continue
        line = re.sub(r"\[\d+:\d+(?:[.:]\d+)?\]", "", raw)
        line = re.sub(r"<\d+:\d+(?:[.:]\d+)?>", "", line).strip()
        for mm, ss in stamps:
            out.append((int(mm) * 60 + float(ss.replace(":", ".")) - offset, line))
    out.sort(key=lambda x: x[0])
    return out


def _get(path, params):
    url = API + path + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=10) as f:
            return json.load(f)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def _score(item, duration):
    s = 0
    if item.get("syncedLyrics"):
        s += 10
    elif item.get("plainLyrics"):
        s += 3
    else:
        return -1
    d = item.get("duration") or 0
    if duration and d:
        diff = abs(d - duration)
        s += 6 if diff < 3 else 3 if diff < 8 else -6 if diff > 30 else 0
    return s


def _lookup(track):
    dur = track.duration or 0
    candidates = []
    song, artist = track.names()
    if song and artist:
        params = {"track_name": song, "artist_name": artist.split(" ft.")[0].split(",")[0]}
        if dur:
            params["duration"] = int(round(dur))
        item = _get("get", params)
        if item and item.get("syncedLyrics"):
            return item
        if item:
            candidates.append(item)
    queries = []
    if song:
        queries.append(("q", (song + " " + artist.split(" ft.")[0]).strip()))
    ct = clean_title(track.title)
    if ct:
        queries.append(("q", ct))
        words = ct.split()
        if len(words) > 3:  # title + artist names: try just the first words too
            queries.append(("track_name", " ".join(words[:3])))
    seen = set()
    for key, q in queries[:3]:
        if (key, q) in seen:
            continue
        seen.add((key, q))
        res = _get("search", {key: q}) or []
        candidates.extend(res[:10])
        best = max(candidates, key=lambda i: _score(i, dur), default=None)
        if best and _score(best, dur) >= 13:
            return best
    best = max(candidates, key=lambda i: _score(i, dur), default=None)
    return best if best and _score(best, dur) > 0 else None


def _cache_path(track):
    h = hashlib.sha1(track.key().encode("utf-8")).hexdigest()[:16]
    return CACHE / "lyrics" / (h + ".json")


def fetch(track):
    """Returns Lyrics, or None when nothing was found. May raise on network errors."""
    path = _cache_path(track)
    data = None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("none") and time.time() - data.get("at", 0) > RETRY_MISSING:
            data = None
    except (OSError, ValueError):
        data = None
    if data is None:
        item = _lookup(track)
        data = {"at": int(time.time())}
        if item:
            data.update({"synced": item.get("syncedLyrics"), "plain": item.get("plainLyrics")})
        else:
            data["none"] = True
        try:
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    fix = romanize if SETTINGS.get("romanize", True) else (lambda s: s)
    if data.get("synced"):
        lines = [(t, fix(x)) for t, x in parse_lrc(data["synced"])]
        if lines:
            return Lyrics(lines, True)
    if data.get("plain"):
        return Lyrics([(None, fix(x.strip())) for x in data["plain"].splitlines()], False)
    return None
