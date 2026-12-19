"""Lets other commands control a running player: `music ctl next`, the Termux
notification buttons and share-to-play all go through this.

A localhost TCP socket with a random token, written to the data folder.
"""

import json
import os
import secrets
import socket
import threading

from .config import DATA

FILE = DATA / "control.json"
COMMANDS = ("ping", "toggle", "play", "pause", "next", "prev", "like", "add", "playnow", "status")


class ControlServer:
    def __init__(self, handler):
        self.handler = handler  # handler(cmd, arg) -> dict, called on the server thread
        self.token = secrets.token_hex(16)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        try:
            DATA.mkdir(parents=True, exist_ok=True)
            tmp = FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps({"port": self.port, "token": self.token, "pid": os.getpid()}))
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, FILE)
        except OSError:
            pass
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    def _client(self, conn):
        with conn:
            conn.settimeout(5)
            try:
                data = b""
                while not data.endswith(b"\n") and len(data) < 65536:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    data += chunk
                msg = json.loads(data or b"{}")
                if msg.get("token") != self.token:
                    reply = {"ok": False, "error": "bad token"}
                elif msg.get("cmd") not in COMMANDS:
                    reply = {"ok": False, "error": "unknown command"}
                else:
                    reply = self.handler(msg["cmd"], msg.get("arg")) or {"ok": True}
            except (OSError, ValueError) as e:
                reply = {"ok": False, "error": str(e)}
            try:
                conn.sendall(json.dumps(reply).encode() + b"\n")
            except OSError:
                pass

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass
        try:
            info = json.loads(FILE.read_text())
            if info.get("pid") == os.getpid():
                FILE.unlink()
        except (OSError, ValueError):
            pass


def send(cmd, arg=None, timeout=3.0):
    """Send a command to a running player. Returns its reply, or None if none is running."""
    try:
        info = json.loads(FILE.read_text())
    except (OSError, ValueError):
        return None
    try:
        with socket.create_connection(("127.0.0.1", int(info["port"])), timeout=timeout) as s:
            s.sendall(json.dumps({"token": info["token"], "cmd": cmd, "arg": arg}).encode() + b"\n")
            data = b""
            while not data.endswith(b"\n"):
                chunk = s.recv(4096)
                if not chunk:
                    break
                data += chunk
            return json.loads(data or b"{}")
    except (OSError, ValueError, KeyError):
        return None
