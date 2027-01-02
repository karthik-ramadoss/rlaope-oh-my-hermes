"""Run the person's own status line command for the conversation on screen.

The command changes only through its own call, which the Settings dialog makes. A
run names no command, only the digest of the one the person saved, so neither a
stray request nor an edited file gets another one started. Nothing from Hermes, a
project or a plugin reaches the command line: the conversation is JSON on
standard input.
"""

from __future__ import annotations

from contextlib import suppress
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
import threading
import time

from environment import _is_link, _workspaces

TIMEOUT = 3.0
MAX_COMMAND = 2000
MAX_OUTPUT = 16 * 1024
MAX_LINES = 3
MAX_LINE = 1000
_WINDOWS = {"5h": "five_hour", "five hours": "five_hour", "5 hours": "five_hour", "5 hour": "five_hour",
            "session": "five_hour", "current session": "five_hour",
            "7d": "seven_day", "weekly": "seven_day", "week": "seven_day", "current week": "seven_day",
            "7 days": "seven_day", "7 day": "seven_day"}


def _file() -> Path:
    env = dict(os.environ)
    env.setdefault("HOME", str(Path.home()))
    return _workspaces(env).parent / "status-line.json"


def _checked(command):
    if not isinstance(command, str) or not command.strip() or len(command) > MAX_COMMAND or "\0" in command:
        raise ValueError("Enter a status line command in Settings.")
    return command


def _digest(command):
    return sha256(command.encode("utf-8", "surrogatepass")).hexdigest()


def save(params):
    """Keep the command from the Settings dialog. An empty one removes it."""
    if set(params) != {"command"}:
        raise ValueError("Unexpected status line parameters.")
    path, temporary = _file(), None
    try:
        if params["command"] == "":
            path.unlink(missing_ok=True)
            return {"digest": ""}
        command = _checked(params["command"])
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as stream:
            temporary = stream.name
            json.dump({"command": command}, stream)
        os.replace(temporary, path)
        return {"digest": _digest(command)}
    except OSError:
        if temporary:
            with suppress(OSError):
                os.unlink(temporary)
        raise ValueError("The status line command could not be saved on this device.") from None


def saved(digest):
    """The kept command, if it is still the one the person saved."""
    path = _file()
    command = None
    with suppress(OSError, ValueError, KeyError, TypeError, RecursionError):
        if not _is_link(path):
            with path.open("rb") as stream:
                command = _checked(json.loads(stream.read(64 * 1024))["command"])
    if command is None or not isinstance(digest, str) or _digest(command) != digest:
        raise ValueError("The saved command is missing or was changed outside Settings. Save it again in Settings.")
    return command


def _word(value):
    return value if isinstance(value, str) and value else None


def _count(value):
    return value if type(value) is int and value >= 0 else None


def _limits(usage, provider):
    """The windows of the account in use, from the last reading the app made."""
    result = {}
    accounts = usage.get("accounts") if isinstance(usage, dict) else None
    for account in accounts if isinstance(accounts, list) else []:
        if account.get("active") is not True or account.get("provider") != provider:
            continue
        for row in account.get("windows") or []:
            name = _WINDOWS.get(str(row.get("label")).lower())
            reset = row.get("resets_at")
            if name and name not in result and row.get("scope") == "account" and (not reset or reset > time.time()):
                result[name] = {"used_percentage": row.get("used_percent"), "resets_at": reset}
    return result


def describe(profile, stored="", info=None, cost=None, usage_reading=None):
    """Claude Code's field names where the meaning is the same. Unknown values are null."""
    info = info or {}
    usage = info.get("usage") if isinstance(info.get("usage"), dict) else {}
    used, size = _count(usage.get("context_used")), _count(usage.get("context_max"))
    percent = round(min(100, used / size * 100), 1) if used is not None and size else None
    amount = (cost or {}).get("usd")
    known = type(amount) in (int, float) and math.isfinite(amount)
    cwd, model = _word(info.get("cwd")), _word(info.get("model"))
    return {
        "hook_event_name": "Status",
        "session_id": stored or None,
        "session_name": _word(info.get("title")),
        "cwd": cwd,
        "workspace": {"current_dir": cwd, "project_dir": cwd if info.get("project") == "folder" else None},
        "model": {"id": model, "display_name": model},
        "provider": _word(info.get("provider")),
        "effort": {"level": _word(info.get("reasoning_effort"))},
        "context_window": {
            "context_window_size": size,
            "used_tokens": used,
            "used_percentage": percent,
            "remaining_percentage": None if percent is None else round(100 - percent, 1),
            "total_input_tokens": _count(usage.get("input")),
            "total_output_tokens": _count(usage.get("output")),
        },
        "cost": {"total_cost_usd": amount if known else None,
                 "estimated": bool(known and (cost.get("estimated") or cost.get("partial")))},
        "rate_limits": _limits(usage_reading, info.get("provider")),
        "running": info.get("running") is True,
        "profile": profile,
    }


def _stop(process):
    """Stop the command and everything it started in its own process group."""
    if sys.platform == "win32":
        if process.poll() is None:
            with suppress(OSError, subprocess.SubprocessError):
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], check=False, timeout=5,
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        with suppress(OSError):
            os.killpg(process.pid, signal.SIGKILL)
    with suppress(OSError):
        process.kill()


class _Reader(threading.Thread):
    """Keep the first bytes. More than the limit ends the command."""

    def __init__(self, stream, full=None):
        super().__init__(daemon=True)
        self.stream, self.full, self.data = stream, full, b""
        self._left = threading.Event()
        self.start()

    def _wait(self):
        """False once the reader was told to leave. Windows pipes cannot be polled."""
        if sys.platform == "win32":
            return True
        poll = select.poll()
        poll.register(self.stream, select.POLLIN)
        while not poll.poll(50):
            if self._left.is_set():
                return False
        return True

    def run(self):
        with suppress(OSError, ValueError):
            while self._wait() and (chunk := self.stream.read1(4096)):
                room = MAX_OUTPUT - len(self.data)
                self.data += chunk[:room]
                if len(chunk) >= room and self.full:
                    self.full()
                    return

    def settle(self, seconds):
        # A program that left the command's group can hold the pipe open for as long as it runs.
        self.join(seconds)
        self._left.set()
        if sys.platform != "win32":
            self.join(1)
        if not self.is_alive():
            self.stream.close()


class StatusLine:
    def __init__(self, home, *, timeout=TIMEOUT, environ=None):
        # The environment the app itself was started with. Never the one built for Hermes.
        self._env = dict(os.environ if environ is None else environ)
        self.home, self.timeout = home, timeout
        self._one = threading.Lock()
        self._lock = threading.Lock()
        self._process = None
        self._closed = False

    def close(self):
        with self._lock:
            self._closed = True
            if self._process:
                _stop(self._process)

    def _start(self, command):
        options = ({"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32"
                   else {"start_new_session": True})
        argv = command if sys.platform == "win32" else ["/bin/sh", "-c", command]
        with self._lock:
            if self._closed:
                raise ValueError("This profile has been disconnected.")
            # The home folder, never the project: a relative command cannot pick up a project's file.
            self._process = subprocess.Popen(
                argv, shell=sys.platform == "win32", cwd=self.home, env=self._env, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options)
            return self._process

    def run(self, command, payload):
        _checked(command)
        with self._one:
            try:
                process = self._start(command)
            except OSError:
                return {"lines": [], "error": "The command could not start."}
            readers = []
            try:
                return self._finish(process, payload, readers)
            finally:
                with self._lock:
                    _stop(process)
                    self._process = None
                process.wait()
                for reader in readers:
                    reader.settle(.5)

    def _finish(self, process, payload, readers):
        deadline = time.monotonic() + self.timeout
        full = threading.Event()

        def flood():
            full.set()
            _stop(process)

        def feed():
            # A command may ignore its input and leave before reading it.
            with suppress(OSError, ValueError):
                with process.stdin as stream:
                    stream.write(json.dumps(payload).encode() + b"\n")

        threading.Thread(target=feed, daemon=True).start()
        out, err = _Reader(process.stdout, flood), _Reader(process.stderr)
        readers += out, err
        try:
            code = process.wait(max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            return {"lines": [], "error": f"The command took longer than {self.timeout:g} seconds."}
        # Something left in the background can hold the output open. Do not wait for it.
        for reader in (out, err):
            reader.join(min(.2, max(0, deadline - time.monotonic())))
        text = out.data.decode("utf-8", "replace")
        if code and not full.is_set():
            detail = next((line.strip() for line in err.data.decode("utf-8", "replace").splitlines()
                           if line.strip()), "")
            return {"lines": [], "error": f"The command ended with code {code}." + (" " + detail[:200] if detail else "")}
        lines = [line[:MAX_LINE] for line in text.replace("\r\n", "\n").split("\n")]
        while lines and not lines[-1].strip():
            lines.pop()
        return {"lines": lines[:MAX_LINES], "error": ""}


def session_cost(env, stored):
    if not stored or not env.get("OMH_HOME"):
        return {}
    try:
        from timeline import session_cost as read
    except ImportError:  # An older OMH. The command sees a null cost.
        return {}
    return read(Path(env["HERMES_HOME"]), Path(env["OMH_HOME"]), stored)
