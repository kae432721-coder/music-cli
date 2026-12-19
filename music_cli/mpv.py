"""Runs mpv in the background and talks to it over its JSON IPC.

POSIX uses a Unix socket; Windows uses a named pipe (read without blocking
via PeekNamedPipe, so no pywin32 is needed).
"""

import json
import os
import queue
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time

from .config import IS_TERMUX, IS_WINDOWS, SETTINGS

if IS_WINDOWS:
    import ctypes
    import msvcrt
    from ctypes import wintypes


class MpvError(Exception):
    pass


def find_mpv():
    custom = SETTINGS.get("mpv_path") or os.environ.get("MUSIC_CLI_MPV")
    if custom and os.path.exists(custom):
        return custom
    for name in (("mpv.exe", "mpv") if IS_WINDOWS else ("mpv",)):
        p = shutil.which(name)
        if p:
            return p
    if IS_WINDOWS:
        for p in _windows_mpv_candidates():
            if p and os.path.isfile(p):
                return p
    return None


def _exe_in(path):
    """mpv.exe for a folder, an .exe path or a registry DisplayIcon value."""
    if not path:
        return None
    path = path.strip().strip('"')
    path = re.sub(r",\s*-?\d+$", "", path).strip('"')
    if path.lower().endswith(".exe"):
        path = os.path.dirname(path)
    return os.path.join(path, "mpv.exe")


def _registry_mpv():
    """Installers (winget's shinchiro.mpv, chocolatey, ...) record where they put mpv."""
    try:
        import winreg
    except ImportError:
        return []
    found = []
    hives = (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE)
    for hive in hives:
        try:
            with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\mpv.exe") as k:
                found.append(winreg.QueryValueEx(k, None)[0])
        except OSError:
            pass
    uninstall = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                 (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                 (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")]
    for hive, path in uninstall:
        try:
            root = winreg.OpenKey(hive, path)
        except OSError:
            continue
        with root:
            i = 0
            while True:
                try:
                    name = winreg.EnumKey(root, i)
                except OSError:
                    break
                i += 1
                try:
                    with winreg.OpenKey(root, name) as k:
                        def val(v):
                            try:
                                return str(winreg.QueryValueEx(k, v)[0])
                            except OSError:
                                return ""
                        title = val("DisplayName").lower()
                        if "mpv" not in title or "mpv.net" in title:
                            continue
                        found += [_exe_in(val("InstallLocation")), _exe_in(val("DisplayIcon"))]
                except OSError:
                    continue
    return found


def _windows_mpv_candidates():
    env = os.environ.get
    local = env("LOCALAPPDATA", "")
    found = list(_registry_mpv())
    bases = [env("ProgramFiles", ""), env("ProgramW6432", ""), env("ProgramFiles(x86)", ""),
             os.path.join(local, "Programs") if local else ""]
    for base in bases:
        if not base:
            continue
        for sub in ("mpv", "MPV Player", "mpv-player", "mpv (shinchiro build)"):
            found.append(os.path.join(base, sub, "mpv.exe"))
        try:  # any folder with "mpv" in its name, one level down
            for d in os.listdir(base):
                if "mpv" in d.lower() and "mpv.net" not in d.lower():
                    found.append(os.path.join(base, d, "mpv.exe"))
        except OSError:
            pass
    home = os.path.expanduser("~")
    found += [
        os.path.join(local, "Microsoft", "WinGet", "Links", "mpv.exe") if local else "",
        os.path.join(home, "scoop", "apps", "mpv", "current", "mpv.exe"),
        os.path.join(home, "scoop", "shims", "mpv.exe"),
        os.path.join(env("ProgramData", "C:\\ProgramData"), "chocolatey", "bin", "mpv.exe"),
    ]
    winget_pkgs = os.path.join(local, "Microsoft", "WinGet", "Packages") if local else ""
    if winget_pkgs and os.path.isdir(winget_pkgs):
        for d in os.listdir(winget_pkgs):
            if "mpv" in d.lower():
                for root, _dirs, files in os.walk(os.path.join(winget_pkgs, d)):
                    if "mpv.exe" in files:
                        found.append(os.path.join(root, "mpv.exe"))
                    if root.count(os.sep) - winget_pkgs.count(os.sep) > 3:
                        _dirs[:] = []
    return found


class _UnixConn:
    def __init__(self, path):
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.connect(path)

    def write(self, data):
        self.s.sendall(data)

    def read(self):
        try:
            return self.s.recv(65536)
        except OSError:
            return b""

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass


class _PipeConn:
    def __init__(self, path):
        self.f = open(path, "r+b", buffering=0)
        self.h = msvcrt.get_osfhandle(self.f.fileno())
        self.lock = threading.Lock()
        self._peek = ctypes.windll.kernel32.PeekNamedPipe
        self._peek.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                               ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        self._peek.restype = wintypes.BOOL

    def write(self, data):
        with self.lock:
            self.f.write(data)

    def read(self):
        avail = wintypes.DWORD(0)
        while True:
            with self.lock:
                if not self._peek(self.h, None, 0, None, ctypes.byref(avail), None):
                    return b""
                if avail.value:
                    return self.f.read(avail.value)
            time.sleep(0.01)

    def close(self):
        try:
            self.f.close()
        except OSError:
            pass


OBSERVED = ("time-pos", "duration", "pause", "volume", "mute", "path", "media-title",
            "idle-active", "loop-file", "speed", "metadata", "paused-for-cache")


class Mpv:
    def __init__(self):
        exe = find_mpv()
        if not exe:
            raise MpvError("mpv isn't installed (run `music doctor` for the install command)")
        if IS_WINDOWS:
            self.ipc = r"\\.\pipe\music-cli-%d" % os.getpid()
        else:
            self.ipc = os.path.join(tempfile.gettempdir(), "music-cli-%d.sock" % os.getpid())
            try:
                os.unlink(self.ipc)
            except OSError:
                pass
        args = [
            exe, "--idle=yes", "--no-video", "--no-terminal", "--force-window=no",
            "--input-ipc-server=" + self.ipc, "--audio-display=no",
            "--cache=yes", "--demuxer-max-bytes=150MiB", "--demuxer-readahead-secs=600",
            "--gapless-audio=weak", "--prefetch-playlist=yes", "--volume-max=150",
            "--volume=%d" % int(SETTINGS.get("volume", 100)),
            "--network-timeout=20", "--keep-open=no",
        ]
        ao = SETTINGS.get("audio_output")
        if ao:
            args.append("--ao=" + ao)
        elif IS_TERMUX:
            args.append("--ao=pulse,opensles,")
        args += list(SETTINGS.get("mpv_args") or [])
        flags = 0x08000000 if IS_WINDOWS else 0  # CREATE_NO_WINDOW
        self.proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, creationflags=flags)
        self.conn = self._connect()
        self.props = {}
        self._tpos = (None, 0.0)
        self.events = queue.Queue()
        self._pending = {}
        self._rid = 0
        self._lock = threading.Lock()
        self.alive = True
        threading.Thread(target=self._reader, daemon=True).start()
        for i, p in enumerate(OBSERVED, 1):
            self.command("observe_property", i, p, wait=False)

    def _connect(self):
        deadline = time.monotonic() + 15
        last = None
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise MpvError("mpv stopped right after starting (exit code %s)" % self.proc.returncode)
            try:
                return _PipeConn(self.ipc) if IS_WINDOWS else _UnixConn(self.ipc)
            except OSError as e:
                last = e
                time.sleep(0.1)
        raise MpvError("couldn't connect to mpv: %s" % last)

    def _reader(self):
        buf = b""
        while True:
            chunk = self.conn.read()
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                ev = msg.get("event")
                if ev == "property-change":
                    name = msg.get("name")
                    data = msg.get("data")
                    self.props[name] = data
                    if name == "time-pos":
                        self._tpos = (data, time.monotonic())
                elif ev:
                    self.events.put(msg)
                elif "request_id" in msg:
                    slot = self._pending.pop(msg["request_id"], None)
                    if slot:
                        slot[1] = msg
                        slot[0].set()
        self.alive = False
        for slot in list(self._pending.values()):
            slot[0].set()
        self.events.put({"event": "mpv-exit"})

    def command(self, *args, wait=True, timeout=5.0):
        if not self.alive:
            raise MpvError("mpv isn't running")
        with self._lock:
            self._rid += 1
            rid = self._rid
            slot = [threading.Event(), None]
            if wait:
                self._pending[rid] = slot
            data = json.dumps({"command": list(args), "request_id": rid}).encode() + b"\n"
            try:
                self.conn.write(data)
            except OSError as e:
                self._pending.pop(rid, None)
                raise MpvError(str(e))
        if not wait:
            return None
        if not slot[0].wait(timeout):
            self._pending.pop(rid, None)
            raise MpvError("mpv didn't answer: %s" % args[0])
        msg = slot[1] or {}
        if msg.get("error") not in ("success", None):
            raise MpvError(msg.get("error"))
        return msg.get("data")

    def try_command(self, *args, **kw):
        try:
            return self.command(*args, **kw)
        except MpvError:
            return None

    def get(self, prop, default=None):
        try:
            v = self.command("get_property", prop)
            return default if v is None else v
        except MpvError:
            return default

    def set(self, prop, value):
        return self.try_command("set_property", prop, value)

    def position(self):
        """Current playback time, smoothed between mpv's updates."""
        t, at = self._tpos
        if t is None:
            return None
        if self.props.get("pause") or self.props.get("paused-for-cache") or self.props.get("idle-active"):
            return t
        dt = time.monotonic() - at
        return t + min(dt, 0.5) * (self.props.get("speed") or 1.0)

    def reset_position(self):
        self._tpos = (None, 0.0)

    def quit(self):
        if self.alive:
            self.try_command("quit", wait=False)
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.conn.close()
        if not IS_WINDOWS:
            try:
                os.unlink(self.ipc)
            except OSError:
                pass
