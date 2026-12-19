"""Android (Termux) extras: audio output setup and notification controls."""

import shlex
import shutil
import subprocess
import sys

NOTIF_ID = "music-cli"


def setup_audio():
    """Start PulseAudio with the OpenSL ES sink, like the original script did."""
    if not shutil.which("pulseaudio"):
        return
    subprocess.run(["pulseaudio", "--start", "--exit-idle-time=-1"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if shutil.which("pactl"):
        mods = subprocess.run(["pactl", "list", "short", "modules"], capture_output=True, text=True).stdout
        if "module-sles-sink" not in mods:
            subprocess.run(["pactl", "load-module", "module-sles-sink"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Notifier:
    """Media notification with play/pause/next/previous buttons (needs Termux:API)."""

    def __init__(self):
        self.ok = bool(shutil.which("termux-notification"))
        self.last = None
        base = "%s -m music_cli ctl" % shlex.quote(sys.executable)
        self.cmd = {k: "%s %s" % (base, k) for k in ("toggle", "next", "prev")}

    def update(self, title, artist, paused):
        if not self.ok:
            return
        state = (title, artist, paused)
        if state == self.last:
            return
        self.last = state
        args = ["termux-notification", "--id", NOTIF_ID, "--type", "media", "--alert-once",
                "--title", title or "music-cli", "--content", artist or ("Paused" if paused else "Playing"),
                "--media-play", self.cmd["toggle"], "--media-pause", self.cmd["toggle"],
                "--media-next", self.cmd["next"], "--media-previous", self.cmd["prev"],
                "--icon", "pause" if paused else "play_arrow"]
        try:
            subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             stdin=subprocess.DEVNULL)
        except OSError:
            self.ok = False

    def remove(self):
        if self.ok:
            subprocess.run(["termux-notification-remove", NOTIF_ID],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
