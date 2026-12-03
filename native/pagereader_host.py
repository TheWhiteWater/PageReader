#!/usr/bin/env python3
"""Native messaging host for the PageReader extension: starts server.py when it is not running.

Chrome starts this script for chrome.runtime.sendNativeMessage("io.github.thewhitewater.pagereader", {"cmd": "start"}),
writes one message to stdin (4-byte length + JSON) and reads one reply the same way. The only command is
"start": if nothing listens on 127.0.0.1:$PAGEREADER_PORT (3610), the server is launched detached (its own
session, so it outlives this script), with output in logs/server.log. Installed by native/install.sh.

Settings come from the environment, then from pagereader.env in the repo root (KEY=VALUE lines, optional, not
tracked by git: Chrome starts this host with the desktop session's environment, so a file is the practical
place for them). Every setting is passed on to the server too. The Python that runs the server:
  1. PAGEREADER_PYTHON
  2. .venv/bin/python in the repo root (made by install.sh)
"""

import json
import os
import pathlib
import socket
import struct
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / "pagereader.env"
LOG = ROOT / "logs" / "server.log"


def read_env_file(path):
    """KEY=VALUE lines; blank lines and # comments skipped, optional quotes stripped, ~ expanded."""
    out = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip().removeprefix("export ").strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        out[key] = os.path.expanduser(value)
    return out


def settings():
    """Environment for the server: pagereader.env, overridden by the real environment."""
    env = read_env_file(ENV_FILE)
    env.update(os.environ)
    return env


def python_for(env):
    if env.get("PAGEREADER_PYTHON"):
        return pathlib.Path(env["PAGEREADER_PYTHON"]).expanduser()
    return ROOT / ".venv" / "bin" / "python"


def read():
    head = sys.stdin.buffer.read(4)
    if len(head) < 4:
        return None
    (n,) = struct.unpack("=I", head)
    return json.loads(sys.stdin.buffer.read(n))


def send(obj):
    data = json.dumps(obj).encode()
    sys.stdout.buffer.write(struct.pack("=I", len(data)) + data)
    sys.stdout.buffer.flush()


def listening(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
        return True
    except OSError:
        return False


def start():
    env = settings()
    port = int(env.get("PAGEREADER_PORT", "3610"))
    if listening(port):
        return {"ok": True, "started": False, "message": "server is already running"}
    python = python_for(env)
    if not python.exists():
        return {"ok": False, "message": f"no python at {python}: run install.sh in {ROOT}"}
    LOG.parent.mkdir(exist_ok=True)
    with open(LOG, "ab") as log, open(os.devnull, "rb") as null:
        p = subprocess.Popen(
            [str(python), str(ROOT / "server.py")],
            cwd=ROOT,
            env=env,
            stdin=null,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )
    return {"ok": True, "started": True, "pid": p.pid}


if __name__ == "__main__":
    msg = read() or {}
    try:
        send(start() if msg.get("cmd") == "start" else {"ok": False, "message": f"unknown command {msg.get('cmd')!r}"})
    except Exception as e:  # the extension shows this text
        send({"ok": False, "message": f"{type(e).__name__}: {e}"})
