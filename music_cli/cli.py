"""Command line entry point: `music <song | link | file | folder | playlist>`."""

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time

from . import __version__, config
from .config import IS_MAC, IS_TERMUX, IS_WINDOWS, SETTINGS

USAGE = """\
music <song name | link | file | folder | playlist>   play it
music liked                     play your liked songs
music <name>                    play ~/<name>.txt or a saved playlist
music -d <song | playlist>      download for offline listening
music history                   songs you played recently
music ctl <toggle|next|prev|like|status|add X|playnow X>
music doctor                    check what's installed
"""


def _install_hint(what):
    if IS_TERMUX:
        return {
            "mpv": "pkg install mpv", "ffmpeg": "pkg install ffmpeg",
            "yt-dlp": 'pip install -U "yt-dlp[default]"', "numpy": "pkg install python-numpy",
            "pillow": "pkg install python-pillow", "js": "pkg install nodejs",
            "termux-api": "pkg install termux-api  (and install the Termux:API app)",
            "pulseaudio": "pkg install pulseaudio",
        }.get(what, "")
    if IS_WINDOWS:
        return {
            "mpv": "winget install -e --id shinchiro.mpv", "ffmpeg": "winget install -e --id Gyan.FFmpeg",
            "yt-dlp": 'py -m pip install -U "yt-dlp[default]"', "numpy": "py -m pip install numpy",
            "pillow": "py -m pip install pillow", "js": "winget install -e --id DenoLand.Deno",
        }.get(what, "")
    if IS_MAC:
        return {
            "mpv": "brew install mpv", "ffmpeg": "brew install ffmpeg",
            "yt-dlp": 'pip install -U "yt-dlp[default]"  (inside the app\'s venv)',
            "numpy": "pip install numpy", "pillow": "pip install pillow", "js": "brew install deno",
        }.get(what, "")
    return {
        "mpv": "sudo apt install mpv   (or your distro's package manager)",
        "ffmpeg": "sudo apt install ffmpeg", "yt-dlp": 'pip install -U "yt-dlp[default]"',
        "numpy": "pip install numpy", "pillow": "pip install pillow",
        "js": "curl -fsSL https://deno.land/install.sh | sh   (or: sudo apt install nodejs)",
    }.get(what, "")


def doctor():
    from .mpv import find_mpv
    from .sources import YouTube
    from .term import detect_color_mode

    ok_all = True

    def line(ok, name, detail="", hint_key=None, required=True):
        nonlocal ok_all
        mark = "✓" if ok else ("✗" if required else "–")
        if not ok and required:
            ok_all = False
        print("  %s %-14s %s" % (mark, name, detail))
        if not ok and hint_key:
            print("      install: %s" % _install_hint(hint_key))

    plat = "Termux (Android)" if IS_TERMUX else "Windows" if IS_WINDOWS else "macOS" if IS_MAC else "Linux"
    print("music-cli %s on %s, Python %s\n" % (__version__, plat, sys.version.split()[0]))
    mpv = find_mpv()
    ver = ""
    if mpv:
        try:
            ver = subprocess.run([mpv, "--version"], capture_output=True, text=True, timeout=10).stdout.split("\n")[0]
        except (OSError, subprocess.TimeoutExpired):
            ver = mpv
    line(bool(mpv), "mpv", ("%s  (%s)" % (ver, mpv)) if mpv else "not found (plays the audio)", "mpv")
    yt = YouTube()
    yver = ""
    if yt.mod:
        yver = "yt-dlp %s (Python module)" % yt.mod.version.__version__
    elif yt.exe:
        yver = "yt-dlp at %s" % yt.exe
    line(yt.available(), "yt-dlp", yver or "not found (finds songs on YouTube)", "yt-dlp")
    js = [n for n in ("deno", "node", "bun", "qjs") if shutil.which(n)]
    line(bool(js), "JS runtime", ", ".join(js) if js else "none (YouTube needs one for many songs)", "js")
    ff = shutil.which("ffmpeg")
    line(bool(ff), "ffmpeg", ff or "not found (visualizer, downloads, local art)", "ffmpeg")
    try:
        import numpy
        line(True, "numpy", numpy.__version__)
    except ImportError:
        line(False, "numpy", "not found (visualizer)", "numpy")
    try:
        import PIL
        line(True, "Pillow", PIL.__version__)
    except ImportError:
        line(False, "Pillow", "not found (album art and colours)", "pillow")
    if IS_TERMUX:
        line(bool(shutil.which("termux-notification")), "termux-api",
             "notification buttons" if shutil.which("termux-notification") else "not found (notification buttons)",
             "termux-api", required=False)
        line(bool(shutil.which("pulseaudio")), "pulseaudio", "", "pulseaudio", required=False)
    print("\n  colours: %s   settings: %s" % (detect_color_mode(SETTINGS.get("color", "auto")), config.CONFIG_FILE))
    print("  downloads go to: %s" % config.music_folder())
    print("\nEverything needed is installed." if ok_all else "\nInstall the items marked ✗, then run `music doctor` again.")
    return 0 if ok_all else 1


def history():
    from .library import Library
    from .ui import fmt_time
    rows = Library.recent(25)
    if not rows:
        print("No plays yet.")
        return 0
    for r in rows:
        when = time.strftime("%d %b %H:%M", time.localtime(r.get("at", 0)))
        title = r.get("title") or r.get("query") or "?"
        artist = r.get("artist") or ""
        dur = fmt_time(r["duration"]) if r.get("duration") else ""
        print("  %s   %s%s  %s" % (when, title, ("  —  " + artist) if artist else "", dur))
    return 0


def ctl(argv):
    from .control import send
    if not argv:
        print("usage: music ctl <toggle|play|pause|next|prev|like|status|ping|add X|playnow X>")
        return 2
    cmd, arg = argv[0], " ".join(argv[1:]) or None
    reply = send(cmd, arg)
    if reply is None:
        print("music-cli isn't running.")
        return 1
    if not reply.get("ok"):
        print("error: %s" % reply.get("error"))
        return 1
    if cmd == "status":
        if reply.get("title"):
            state = "paused" if reply.get("paused") else "playing"
            print("%s (%s of %s): %s%s" % (state, reply.get("index"), reply.get("count"), reply["title"],
                                           ("  by " + reply["artist"]) if reply.get("artist") else ""))
        else:
            print("nothing playing")
    return 0


def download(target):
    from .library import Library
    from .sources import Track, YouTube, describe_target
    yt = YouTube()
    if not yt.available():
        print("yt-dlp isn't installed. Run `music doctor`.")
        return 1
    kind, val = describe_target(target)
    if kind == "playlist-url":
        print("Reading playlist…")
        tracks = yt.playlist(val)
    elif kind == "query":
        hits = yt.search(val, 1)
        tracks = hits[:1]
    else:
        tracks = [t for t in val if not t.local]
    if not tracks:
        print("Nothing to download.")
        return 1
    lib = Library()
    folder = config.music_folder()
    print("Saving %d song%s to %s" % (len(tracks), "s" if len(tracks) != 1 else "", folder))
    failed = 0
    for i, t in enumerate(tracks, 1):
        if isinstance(t, Track) and t.query and not t.url:
            hits = yt.search(t.query, 1)
            if not hits:
                print("  %d/%d  no results for %s" % (i, len(tracks), t.query))
                failed += 1
                continue
            t = hits[0]
        if lib.local_copy(t):
            print("  %d/%d  already saved: %s" % (i, len(tracks), t.label()))
            continue

        def prog(f, i=i, t=t):
            sys.stdout.write("\r  %d/%d  %3d%%  %s" % (i, len(tracks), int(f * 100), t.label()[:60]))
            sys.stdout.flush()

        try:
            path = yt.download(t, folder, prog)
            lib.add_download(t, path)
            sys.stdout.write("\r  %d/%d  saved  %s\n" % (i, len(tracks), os.path.basename(path)))
        except Exception as e:
            failed += 1
            sys.stdout.write("\r  %d/%d  failed: %s (%s)\n" % (i, len(tracks), t.label(), e))
    print("Done." if not failed else "Done, %d failed." % failed)
    return 0 if not failed else 1


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    config.load()
    if argv and argv[0] == "ctl":
        return ctl(argv[1:])
    if argv == ["doctor"]:
        return doctor()
    if argv == ["history"]:
        return history()

    ap = argparse.ArgumentParser(prog="music", usage=USAGE, add_help=False)
    ap.add_argument("target", nargs="*")
    ap.add_argument("-d", "--download", action="store_true")
    ap.add_argument("-s", "--shuffle", action="store_true")
    ap.add_argument("--viz", choices=("bars", "wave", "off"))
    ap.add_argument("--no-art", action="store_true")
    ap.add_argument("-h", "--help", action="store_true")
    ap.add_argument("-V", "--version", action="store_true")
    a = ap.parse_args(argv)
    if a.help:
        print(USAGE)
        return 0
    if a.version:
        print("music-cli", __version__)
        return 0
    if a.viz:
        SETTINGS["viz_style"] = a.viz
    if a.no_art:
        SETTINGS["show_art"] = False

    target = " ".join(a.target).strip()
    if not target:
        try:
            target = input("Song, link or playlist: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 1
        if not target:
            return 1
    if a.download:
        return download(target)
    if target in ("liked", "likes"):
        from .library import LIKED, Library
        if not LIKED.exists() or not Library().liked:
            print("No liked songs yet. Press l while a song plays to like it.")
            return 1

    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("music needs an interactive terminal.")
        return 1

    from .mpv import MpvError, find_mpv
    from .sources import YouTube
    if not find_mpv():
        print("mpv isn't installed. Install it with:\n  %s" % _install_hint("mpv"))
        return 1
    if not YouTube().available():
        print("yt-dlp isn't installed. Install it with:\n  %s" % _install_hint("yt-dlp"))

    def _stop(*_):
        raise SystemExit(0)

    for sig in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, sig):
            try:
                signal.signal(getattr(signal, sig), _stop)
            except (ValueError, OSError):
                pass

    from .ui import App
    try:
        App(target, shuffle=a.shuffle).run()
    except MpvError as e:
        print("music-cli: %s" % e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
