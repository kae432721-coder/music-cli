"""Android (Termux) extras: audio output setup and notification controls."""

import shlex
import shutil
import subprocess
import sys

NOTIF_ID = "music-cli"


def setup_audio():
    """Start PulseAudio with an Android audio sink.

    AAudio is the modern Android output (Termux suggests it for Android 8+);
    OpenSL ES, which the original script used, is the fallback.
    """
    if not shutil.which("pulseaudio"):
        return
    subprocess.run(["pulseaudio", "--start", "--exit-idle-time=-1"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not shutil.which("pactl"):
        return
    mods = subprocess.run(["pactl", "list", "short", "modules"], capture_output=True, text=True).stdout
    if "module-aaudio-sink" in mods or "module-sles-sink" in mods:
        return
    for module in ("module-aaudio-sink", "module-sles-sink"):
        r = subprocess.run(["pactl", "load-module", module],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode == 0:
            return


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
