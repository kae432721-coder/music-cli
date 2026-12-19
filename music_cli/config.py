"""Platform detection, folders and the user's settings file."""

import json
import os
import sys
from pathlib import Path

APP = "music-cli"
IS_WINDOWS = os.name == "nt"
IS_MAC = sys.platform == "darwin"
IS_TERMUX = "com.termux" in os.environ.get("PREFIX", "") or os.path.isdir(
    "/data/data/com.termux/files/usr/bin"
)


def _folder(kind):
    home = Path.home()
    if IS_WINDOWS:
        root = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local") / APP
        return root / kind
    if IS_MAC:
        if kind == "cache":
            return home / "Library" / "Caches" / APP
        return home / "Library" / "Application Support" / APP
    if kind == "cache":
        return Path(os.environ.get("XDG_CACHE_HOME") or home / ".cache") / APP
    return Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share") / APP


DATA = _folder("data")
CACHE = _folder("cache")
PLAYLISTS = DATA / "playlists"
CONFIG_FILE = DATA / "config.json"


def music_folder():
    """Where offline downloads go."""
    custom = SETTINGS.get("download_dir")
    if custom:
        return Path(custom).expanduser()
    if IS_TERMUX:
        shared = Path.home() / "storage" / "music"
        if shared.is_dir():
            return shared / APP
    return Path.home() / "Music" / APP


DEFAULTS = {
    # look
    "layout": "stage",          # stage | sing | split   (c switches while playing)
    "big_text": True,           # title and lyrics in big line letters; false for plain text
    "viz_style": "bars",        # bars | wave | off
    "beat_style": "cycle",      # cycle | glow | off  (what the visualizer does on beats)
    "beat_flash": True,         # older switch; false turns the beat effect off
    "romanize": True,           # Devanagari / Gurmukhi lyrics -> Roman letters
    "color": "auto",            # auto | truecolor | 256
    "accent": None,             # "#RRGGBB" forces one accent colour
    "terminal_bg": None,        # "#RRGGBB" of your terminal background, if it can't be detected
    "fps": 30,
    # playback
    "volume": 100,
    "autoplay": True,           # play related songs when the queue ends
    "normalize": True,          # even out loudness between songs
    "audio_output": None,       # mpv --ao value; None picks a sensible default
    "mpv_path": None,
    "mpv_args": [],
    # timing nudges in seconds (positive = later)
    "lyrics_offset": 0.0,
    "viz_offset": 0.0,
    # downloads
    "download_format": "original",  # original | mp3
    "download_dir": None,
}

SETTINGS = dict(DEFAULTS)


def log(*parts):
    """Debug log, only when MUSIC_CLI_LOG points to a file."""
    path = os.environ.get("MUSIC_CLI_LOG")
    if path:
        try:
            import time
            with open(path, "a", encoding="utf-8") as f:
                f.write("%.3f %s\n" % (time.time(), " ".join(str(p) for p in parts)))
        except OSError:
            pass


def ensure_dirs():
    for d in (DATA, CACHE, PLAYLISTS, CACHE / "lyrics", CACHE / "viz"):
        d.mkdir(parents=True, exist_ok=True)


def load():
    ensure_dirs()
    if CONFIG_FILE.exists():
        try:
            user = json.loads(CONFIG_FILE.read_text(encoding="utf-8-sig"))
            if isinstance(user, dict):
                SETTINGS.update({k: v for k, v in user.items() if k in DEFAULTS})
        except (OSError, ValueError):
            pass
    else:
        save()
    return SETTINGS


def save():
    try:
        ensure_dirs()
        tmp = CONFIG_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(SETTINGS, indent=2), encoding="utf-8")
        os.replace(tmp, CONFIG_FILE)
    except OSError:
        pass
