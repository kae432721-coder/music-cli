"""Where songs come from: YouTube (via yt-dlp), links, local files and playlists."""

import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .config import IS_WINDOWS, PLAYLISTS, SETTINGS

AUDIO_EXT = {".mp3", ".m4a", ".aac", ".opus", ".ogg", ".oga", ".flac", ".wav", ".wma", ".webm",
             ".mka", ".alac", ".aiff", ".aif", ".mp4"}
FORMAT = "bestaudio[acodec=opus]/bestaudio/best"
STREAM_TTL = 4 * 3600  # YouTube stream links expire after ~6 h


@dataclass
class Track:
    title: str
    url: str = ""                 # web page link, or "" for a search
    id: str = ""                  # YouTube video id
    artist: str = ""              # singer, from song metadata (not the uploader)
    channel: str = ""             # who uploaded it on YouTube
    track: str = ""               # song name from metadata, if known
    duration: float = 0.0
    thumb: str = ""
    local: str = ""               # path of a file on disk
    query: str = ""               # search text still to be looked up
    origin: str = ""              # "autoplay" for songs added by autoplay
    bad: bool = field(default=False, repr=False)  # failed to load; skipped when moving on
    stream: str = field(default="", repr=False)
    stream_at: float = field(default=0.0, repr=False)

    def key(self):
        return self.id or self.local or self.url or self.query or self.title

    def needs_resolve(self):
        if self.local:
            return False
        return not self.stream or time.time() - self.stream_at > STREAM_TTL

    def source(self):
        return self.local or self.stream

    def to_dict(self):
        d = asdict(self)
        d.pop("stream", None)
        d.pop("stream_at", None)
        d.pop("bad", None)
        return {k: v for k, v in d.items() if v}

    @classmethod
    def from_dict(cls, d):
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**{"title": d.get("title") or "Unknown", **known})

    def label(self):
        return self.title or self.query or self.url or "Unknown"

    def names(self):
        """(song, artist) cleaned up for showing: 'Poh Di Raat', 'Diljit Dosanjh'."""
        if self.query and not self.url and not self.local and self.title == self.query:
            return self.query, ""
        if self.title.startswith(("http://", "https://")):
            return self.title, ""
        from .names import display_names
        return display_names(self)


def is_url(s):
    return bool(re.match(r"^[a-z][a-z0-9+.-]*://", s.strip(), re.I))


def yt_id(url):
    m = re.search(r"(?:v=|youtu\.be/|/shorts/|/embed/|/live/)([A-Za-z0-9_-]{11})", url)
    return m.group(1) if m else ""


def is_yt_playlist(url):
    return "list=" in url and ("youtube.com" in url or "youtu.be" in url) and (
        "/playlist" in url or not yt_id(url))


def _js_runtime_args():
    args = []
    for name in ("deno", "node", "bun"):
        if shutil.which(name):
            args += ["--js-runtimes", name]
    if shutil.which("qjs"):
        args += ["--js-runtimes", "quickjs"]
    return args


class YouTube:
    """Thin wrapper over yt-dlp: the Python module if present, else the command."""

    def __init__(self):
        try:
            import yt_dlp  # noqa: F401
            self.mod = yt_dlp
        except ImportError:
            self.mod = None
        self.exe = shutil.which("yt-dlp") or shutil.which("yt-dlp.exe")
        self.js = _js_runtime_args()

    def available(self):
        return bool(self.mod or self.exe)

    def _opts(self, flat=False, playlist=False, end=None):
        argv = list(self.js) + ["-f", FORMAT, "--no-warnings", "--quiet"]
        argv.append("--yes-playlist" if playlist else "--no-playlist")
        if flat:
            argv.append("--flat-playlist")
        if end:
            argv += ["--playlist-end", str(end)]
        return argv

    def extract(self, url, flat=False, playlist=False, end=None):
        argv = self._opts(flat, playlist, end)
        if self.mod:
            opts = self.mod.parse_options(argv).ydl_opts
            opts.update({"quiet": True, "no_warnings": True, "skip_download": True,
                         "socket_timeout": 20, "logger": _Quiet(), "ignoreerrors": False})
            with self.mod.YoutubeDL(opts) as ydl:
                try:
                    info = ydl.extract_info(url, download=False)
                except self.mod.utils.DownloadError as e:
                    raise RuntimeError(_short_error(e)) from None
                if not info:
                    raise RuntimeError("couldn't open that link")
                return ydl.sanitize_info(info)
        if not self.exe:
            raise RuntimeError("yt-dlp isn't installed")
        r = subprocess.run([self.exe, "-J"] + argv + ["--", url], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=90,
                           creationflags=0x08000000 if IS_WINDOWS else 0)
        if r.returncode != 0 or not r.stdout.strip():
            msg = (r.stderr or "").strip().splitlines()
            raise RuntimeError(_short_error(msg[-1]) if msg else "yt-dlp failed")
        return json.loads(r.stdout)

    # -- high level
    def search(self, text, n=5):
        info = self.extract("ytsearch%d:%s" % (n, text), flat=True, playlist=True)
        return [t for t in (_from_entry(e) for e in info.get("entries") or []) if t]

    def playlist(self, url, limit=500):
        info = self.extract(url, flat=True, playlist=True, end=limit)
        return [t for t in (_from_entry(e) for e in info.get("entries") or []) if t]

    def related(self, video_id, limit=25):
        url = "https://www.youtube.com/watch?v=%s&list=RD%s" % (video_id, video_id)
        return self.playlist(url, limit)

    def resolve(self, t):
        """Fill in a Track's stream link (and metadata). Returns the Track."""
        if t.query and not t.url:
            hits = self.search(t.query, 1)
            if not hits:
                raise RuntimeError("no results for “%s”" % t.query)
            h = hits[0]
            t.url, t.id, t.title = h.url, h.id, h.title
            t.duration = t.duration or h.duration
            t.channel = t.channel or h.channel
        info = self.extract(t.url)
        if info.get("_type") == "playlist":
            entries = info.get("entries") or []
            if not entries:
                raise RuntimeError("empty playlist")
            info = entries[0]
        stream = info.get("url")
        if not stream:
            for f in info.get("requested_formats") or []:
                if f.get("url") and f.get("acodec") not in (None, "none"):
                    stream = f["url"]
                    break
        if not stream:
            raise RuntimeError("no playable audio found")
        t.stream, t.stream_at = stream, time.time()
        t.id = info.get("id") if "youtube" in (info.get("extractor") or "") else t.id
        t.title = info.get("title") or t.title
        t.track = info.get("track") or t.track
        artists = info.get("artists") or info.get("creators") or []
        t.artist = ", ".join(artists[:3]) if artists else (info.get("artist") or info.get("creator") or t.artist)
        t.channel = (info.get("channel") or info.get("uploader") or t.channel or "").replace(" - Topic", "")
        t.duration = info.get("duration") or t.duration
        t.thumb = info.get("thumbnail") or t.thumb
        if t.id:
            t.thumb = "https://i.ytimg.com/vi/%s/mqdefault.jpg" % t.id
        return t

    def download(self, t, folder, progress=None):
        """Save a track as an audio file; returns the file path."""
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        fmt = SETTINGS.get("download_format", "original")
        argv = list(self.js) + ["-f", "bestaudio/best", "--no-playlist", "-x", "--embed-metadata",
                                "--no-warnings", "--newline", "--no-overwrites",
                                "-o", str(folder / "%(title).150B [%(id)s].%(ext)s")]
        argv += ["--audio-format", "mp3", "--audio-quality", "0"] if fmt == "mp3" else \
                ["--audio-format", "best"]
        url = t.url or ("https://www.youtube.com/watch?v=" + t.id)
        if self.mod:
            opts = self.mod.parse_options(argv).ydl_opts
            done = {}

            def hook(d):
                if d.get("status") == "downloading" and progress:
                    tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                    if tot:
                        progress(d.get("downloaded_bytes", 0) / tot)

            def pp(d):
                if d.get("status") == "finished":
                    done["path"] = d.get("info_dict", {}).get("filepath")

            opts.update({"quiet": True, "no_warnings": True, "logger": _Quiet(),
                         "progress_hooks": [hook], "postprocessor_hooks": [pp]})
            with self.mod.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
            path = done.get("path") or (info or {}).get("filepath") or \
                ((info or {}).get("requested_downloads") or [{}])[0].get("filepath")
        else:
            argv += ["--print", "after_move:filepath"]
            r = subprocess.run([self.exe] + argv + ["--", url], capture_output=True, text=True,
                               encoding="utf-8", errors="replace",
                               creationflags=0x08000000 if IS_WINDOWS else 0)
            if r.returncode != 0:
                msg = (r.stderr or "").strip().splitlines()
                raise RuntimeError(msg[-1] if msg else "download failed")
            path = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else None
        if not path or not os.path.exists(path):
            matches = sorted(folder.glob("*[[]%s[]].*" % t.id), key=os.path.getmtime) if t.id else []
            path = str(matches[-1]) if matches else path
        if not path:
            raise RuntimeError("download finished but the file wasn't found")
        return path


def _short_error(e):
    msg = str(e).replace("ERROR: ", "")
    msg = re.sub(r"\[[^\]]+\]\s*[\w-]*:?\s*", "", msg, count=1) if msg.startswith("[") else msg
    if "HTTP Error 404" in msg:
        return "link not found (404)"
    if "Sign in to confirm" in msg:
        return "YouTube wants a sign-in for this one (try again later)"
    if "Video unavailable" in msg or "Private video" in msg:
        return "video unavailable"
    return msg.strip()[:120]


class _Quiet:
    def debug(self, msg):
        pass

    info = warning = debug

    def error(self, msg):
        pass


def _from_entry(e):
    if not e or not e.get("id"):
        return None
    vid = e["id"]
    url = e.get("url") or ""
    if not url.startswith("http") or "youtube" in (e.get("ie_key") or e.get("extractor") or "").lower():
        if len(vid) == 11:
            url = "https://www.youtube.com/watch?v=" + vid
    return Track(
        title=e.get("title") or vid,
        url=url,
        id=vid if len(vid) == 11 else "",
        channel=(e.get("channel") or e.get("uploader") or "").replace(" - Topic", ""),
        duration=float(e.get("duration") or 0),
    )


# ------------------------------------------------------------ parsing input


def local_track(path):
    p = Path(path)
    return Track(title=p.stem, local=str(p.resolve()), url="")


def scan_folder(folder):
    files = [p for p in sorted(Path(folder).rglob("*")) if p.suffix.lower() in AUDIO_EXT and p.is_file()]
    return [local_track(p) for p in files]


def parse_line(line):
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    if is_url(line):
        return Track(title=line, url=line, id=yt_id(line))
    p = Path(line).expanduser()
    if p.is_file():
        return local_track(p)
    return Track(title=line, query=line)


def read_playlist_file(path):
    tracks, title = [], None
    with open(path, encoding="utf-8", errors="replace") as f:
        for raw in f:
            line = raw.strip()
            if line.startswith("#EXTINF"):
                title = line.split(",", 1)[1].strip() if "," in line else None
                continue
            if line.startswith("{"):
                try:
                    tracks.append(Track.from_dict(json.loads(line)))
                except ValueError:
                    pass
                continue
            t = parse_line(line)
            if t:
                if title and not t.local:
                    t.title = title
                tracks.append(t)
            title = None
    return tracks


def find_named_playlist(name):
    for cand in (PLAYLISTS / (name + ".txt"), Path.home() / (name + ".txt"),
                 PLAYLISTS / (name + ".m3u")):
        if cand.is_file():
            return cand
    return None


def describe_target(target):
    """Quick, offline look at what the user typed.

    Returns (kind, value): kind is one of tracks, playlist-url, query.
    """
    target = target.strip().strip('"').strip("'")
    if not target:
        return "tracks", []
    p = Path(target).expanduser()
    if p.is_dir():
        return "tracks", scan_folder(p)
    if p.is_file():
        if p.suffix.lower() in (".txt", ".m3u", ".m3u8"):
            return "tracks", read_playlist_file(p)
        return "tracks", [local_track(p)]
    if is_url(target):
        if is_yt_playlist(target):
            return "playlist-url", target
        return "tracks", [Track(title=target, url=target, id=yt_id(target))]
    named = find_named_playlist(target)
    if named:
        return "tracks", read_playlist_file(named)
    return "query", target
