"""Liked songs, play history and the list of downloaded files."""

import json
import os
import threading
import time

from .config import DATA, PLAYLISTS
from .sources import Track

LIKED = PLAYLISTS / "liked.txt"
HISTORY = DATA / "history.jsonl"
DOWNLOADS = DATA / "downloads.json"


class Library:
    def __init__(self):
        self.lock = threading.Lock()
        self.liked = self._load_liked()
        self.downloads = self._load_json(DOWNLOADS, {})

    # -- helpers
    @staticmethod
    def _load_json(path, default):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return default

    @staticmethod
    def _write(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)

    def _load_liked(self):
        out = []
        try:
            with open(LIKED, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith("{"):
                        try:
                            out.append(Track.from_dict(json.loads(line)))
                        except ValueError:
                            pass
        except OSError:
            pass
        return out

    # -- likes
    def is_liked(self, t):
        k = t.key()
        return any(x.key() == k for x in self.liked)

    def toggle_like(self, t):
        with self.lock:
            k = t.key()
            if self.is_liked(t):
                self.liked = [x for x in self.liked if x.key() != k]
                liked = False
            else:
                self.liked.append(Track.from_dict(t.to_dict()))
                liked = True
            body = "# Liked songs (music-cli). Play them with: music liked\n" + "".join(
                json.dumps(x.to_dict(), ensure_ascii=False) + "\n" for x in self.liked)
            self._write(LIKED, body)
            return liked

    # -- history
    def log_play(self, t):
        rec = {"at": int(time.time()), **t.to_dict()}
        try:
            HISTORY.parent.mkdir(parents=True, exist_ok=True)
            with open(HISTORY, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError:
            pass

    @staticmethod
    def recent(n=25):
        try:
            with open(HISTORY, encoding="utf-8") as f:
                lines = f.readlines()[-n:]
        except OSError:
            return []
        out = []
        for line in reversed(lines):
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
        return out

    # -- downloads
    def local_copy(self, t):
        p = self.downloads.get(t.id or t.key())
        return p if p and os.path.exists(p) else None

    def add_download(self, t, path):
        with self.lock:
            self.downloads[t.id or t.key()] = path
            self._write(DOWNLOADS, json.dumps(self.downloads, indent=1, ensure_ascii=False))
