"""The person's status line command runs bounded, alone and without app secrets."""

from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

ADAPTER = Path(__file__).resolve().parents[1] / "adapter"
sys.path.insert(0, str(ADAPTER))

from bridge import Bridge, Connection, Event  # noqa: E402
import status_line  # noqa: E402
from status_line import MAX_OUTPUT, StatusLine, describe  # noqa: E402


def alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def gone(pid, seconds=3):
    deadline = time.monotonic() + seconds
    while alive(pid) and time.monotonic() < deadline:
        time.sleep(.02)
    return not alive(pid)


class DescribeTest(unittest.TestCase):
    def test_known_values_use_claude_code_names_and_unknown_values_are_null(self):
        later = time.time() + 900
        data = describe("work", "stored", {
            "title": "Fix login", "cwd": "/p", "project": "folder", "model": "m", "provider": "anthropic",
            "reasoning_effort": "high", "running": True, "api_key": "sk-secret",
            "usage": {"context_used": 50_000, "context_max": 200_000, "input": 7, "output": 3, "token": "sk-secret"},
        }, {"usd": 1.25, "estimated": True}, {"accounts": [
            {"active": False, "provider": "anthropic", "windows": [{"label": "5h", "scope": "account", "used_percent": 99}]},
            {"active": True, "provider": "anthropic", "label": "work", "windows": [
                {"label": "5h", "scope": "account", "used_percent": 20, "resets_at": later},
                {"label": "Weekly", "scope": "account", "used_percent": 41, "resets_at": None},
                {"label": "session", "scope": "account", "used_percent": 1, "resets_at": 5},
                {"label": "Window 4", "scope": "model", "used_percent": 1}]}]})
        self.assertEqual(data["session_id"], "stored")
        self.assertEqual(data["session_name"], "Fix login")
        self.assertEqual(data["workspace"], {"current_dir": "/p", "project_dir": "/p"})
        self.assertEqual(data["model"], {"id": "m", "display_name": "m"})
        self.assertEqual(data["context_window"]["used_percentage"], 25.0)
        self.assertEqual(data["context_window"]["remaining_percentage"], 75.0)
        self.assertEqual(data["cost"], {"total_cost_usd": 1.25, "estimated": True})
        self.assertEqual(data["rate_limits"], {"five_hour": {"used_percentage": 20, "resets_at": later},
                                               "seven_day": {"used_percentage": 41, "resets_at": None}})
        self.assertNotIn("sk-secret", json.dumps(data))
        empty = describe("default")
        self.assertIsNone(empty["context_window"]["used_percentage"])
        self.assertIsNone(empty["cost"]["total_cost_usd"])
        self.assertEqual(empty["rate_limits"], {})


@unittest.skipIf(sys.platform == "win32", "The commands below are written for a POSIX shell.")
class StatusLineTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.line = self.make()

    def make(self, **options):
        line = StatusLine(str(self.home), **options)
        self.addCleanup(line.close)
        return line

    def pid(self, name):
        path = self.home / name
        # A cold Python start on a busy machine takes seconds.
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if path.exists() and path.read_text().strip():
                return int(path.read_text())
            time.sleep(.01)
        self.fail(f"{name} was never written")

    def test_json_arrives_on_stdin_and_the_first_lines_come_back(self):
        script = self.home / "line.py"
        script.write_text("import json,sys\nd=json.load(sys.stdin)\n"
                          "print(d['model']['id'])\nprint('둘')\nprint('3')\nprint('4')\n")
        result = self.line.run(f"{sys.executable} {script}", describe("default", info={"model": "m$(touch no)"}))
        self.assertEqual(result, {"lines": ["m$(touch no)", "둘", "3"], "error": ""})
        self.assertFalse((self.home / "no").exists(), "Conversation text must stay data")

    def test_the_documented_example_works_as_printed(self):
        guide = (ADAPTER.parent / "DESKTOP.md").read_text(encoding="utf-8")
        script = self.home / "status-line.py"
        script.write_text(guide.split("```python status-line\n")[1].split("```")[0], encoding="utf-8")
        info = {"model": "m", "cwd": str(self.home), "usage": {"context_used": 90, "context_max": 100}}
        for payload, shown in ((describe("default", "s", info, {"usd": .5, "estimated": True}),
                                f"\x1b[35mm\x1b[0m  {self.home.name}  \x1b[31mcontext 90%\x1b[0m  ~$0.50"),
                               (describe("default"), "\x1b[35mno model\x1b[0m")):
            self.assertEqual(self.line.run(f"{sys.executable} ~/status-line.py".replace("~", str(self.home)), payload),
                             {"lines": [shown], "error": ""})

    def test_runs_from_home_with_only_the_environment_the_app_started_with(self):
        line = self.make(environ={"PATH": "/usr/bin:/bin", "MINE": "yes"})
        result = line.run('pwd; echo "$MINE"; env | grep -c -E "HERMES|OMH_" || true', {})
        self.assertEqual(result["lines"], [str(self.home), "yes", "0"])

    def test_a_slow_command_is_stopped_with_everything_it_started(self):
        line = self.make(timeout=.6)
        began = time.monotonic()
        result = line.run(f"sleep 60 & echo $! > {self.home}/child; echo $$ > {self.home}/shell; wait", {})
        self.assertLess(time.monotonic() - began, 3)
        self.assertEqual(result, {"lines": [], "error": "The command took longer than 0.6 seconds."})
        self.assertTrue(gone(self.pid("child")))
        self.assertTrue(gone(self.pid("shell")))

    def test_a_program_left_in_the_background_neither_delays_the_line_nor_stays(self):
        began = time.monotonic()
        result = self.line.run(f"sleep 60 & echo $! > {self.home}/child; echo ready", {})
        self.assertLess(time.monotonic() - began, 2)
        self.assertEqual(result["lines"], ["ready"])
        self.assertTrue(gone(self.pid("child")))

    def test_a_program_that_left_the_group_keeps_no_thread_or_pipe_here(self):
        script = self.home / "leave.py"
        script.write_text("import os,sys,time\nif os.fork() == 0:\n    os.setsid()\n"
                          f"    open({str(self.home / 'left')!r}, 'w').write(str(os.getpid()))\n    time.sleep(60)\n")
        pipes = []
        finish = self.line._finish

        def watched(process, payload, readers):
            pipes.extend([process.stdout, process.stderr])
            return finish(process, payload, readers)

        before = threading.active_count()
        with patch.object(self.line, "_finish", watched):
            self.line.run(f"{sys.executable} {script}", {})
        pid = self.pid("left")
        self.addCleanup(lambda: alive(pid) and os.kill(pid, signal.SIGKILL))
        self.assertTrue(alive(pid), "It really outlived the command")
        self.assertEqual([pipe.closed for pipe in pipes], [True, True])
        self.assertEqual(threading.active_count(), before)

    def test_endless_output_is_cut_and_stopped(self):
        began = time.monotonic()
        result = self.line.run(f"echo $$ > {self.home}/shell; exec yes line", {})
        self.assertLess(time.monotonic() - began, 2.5)
        self.assertEqual(result, {"lines": ["line"] * 3, "error": ""})
        self.assertTrue(gone(self.pid("shell")))
        self.assertEqual(len(self.line.run(f"head -c {MAX_OUTPUT * 4} /dev/zero | tr '\\0' x", {})["lines"][0]), 1000)

    def test_failures_give_a_short_reason_and_the_next_run_works(self):
        result = self.line.run("echo shown; echo 'no such tool' >&2; exit 7", {})
        self.assertEqual(result, {"lines": [], "error": "The command ended with code 7. no such tool"})
        self.assertEqual(self.line.run("exit 0", {}), {"lines": [], "error": ""})
        for bad in (None, "", "  ", "x" * 2001, "a\0b", ["ls"]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.line.run(bad, {})

    def test_only_one_command_runs_at_a_time(self):
        command = f"test -e {self.home}/busy && echo clash; touch {self.home}/busy; sleep .15; rm {self.home}/busy"
        results = []
        threads = [threading.Thread(target=lambda: results.append(self.line.run(command, {}))) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5)
        self.assertEqual(results, [{"lines": [], "error": ""}] * 3)

    def test_closing_stops_a_running_command_and_refuses_another(self):
        worker = threading.Thread(target=lambda: self.line.run(f"echo $$ > {self.home}/shell; sleep 60", {}))
        worker.start()
        pid = self.pid("shell")
        self.line.close()
        self.assertTrue(gone(pid, 1))
        worker.join(3)
        self.assertFalse(worker.is_alive())
        with self.assertRaises(ValueError):
            self.line.run("echo late", {})

    def test_quitting_the_app_ends_the_command(self):
        # The real adapter loop with a stand-in connection. Closing its input is how the app leaves.
        script = f"""
import runpy, sys, types
sys.path.insert(0, {str(ADAPTER)!r})
import bridge, status_line
class Conn(bridge.Connection):
    def __init__(self): self.status = status_line.StatusLine({str(self.home)!r}, timeout=30); self.tasks = types.SimpleNamespace(tick=lambda: None)
    def poll(self): pass
    def read(self, method, p): return self.status.run(p["command"], {{}})
    def close(self): self.status.close()
make = bridge.Bridge
def start(*a, **k):
    b = make(*a, **k); b.connection = Conn(); return b
bridge.Bridge = start
bridge.main()
"""
        env = dict(os.environ, HOME=str(self.home), HERMES_HOME=str(self.home), OMH_HOME=str(self.home / "omh"))
        child = subprocess.Popen([sys.executable, "-I", "-c", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 env=env, text=True)
        self.addCleanup(child.stdout.close)
        try:
            child.stdin.write(json.dumps({"id": 1, "method": "statusline.run", "params": {
                "command": f"echo $$ > {self.home}/shell; sleep 60"}}) + "\n")
            child.stdin.flush()
            pid = self.pid("shell")
            self.addCleanup(lambda: alive(pid) and os.kill(pid, signal.SIGKILL))
            child.stdin.close()
            self.assertTrue(gone(pid, 1.5), "The command must end within the app's two second grace period")
            child.wait(5)
        finally:
            child.kill()
            child.wait()


class BridgeTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.client = Mock()
        self.client.call.return_value = {"session_id": "live", "stored_session_id": "stored",
                                         "info": {"model": "m", "provider": "local", "cwd": str(self.root)}}
        self.conn = Connection(self.client, {"HOME": str(self.root), "HERMES_HOME": str(self.root),
                                             "OMH_HOME": str(self.root / "omh"), "HERMES_KEY": "sk-secret"},
                               {"profile": "default"}, Mock())
        self.addCleanup(self.conn.close)
        self.conn.handle("session.create", {"project": "folder", "cwd": str(self.root)})
        self.client.call.reset_mock()
        where = patch.object(status_line, "_file", lambda: self.root / "app" / "status-line.json")
        where.start()
        self.addCleanup(where.stop)
        self.digest = Bridge(Mock()).handle("statusline.save", {"command": "mine"})["digest"]

    def test_only_the_saved_command_runs(self):
        kept = self.root / "app" / "status-line.json"
        if sys.platform != "win32":
            self.assertEqual(kept.stat().st_mode & 0o777, 0o600)
        with patch.object(self.conn.status, "run", return_value={"lines": [], "error": ""}) as run:
            for bad in ({"command": "other"}, {"command": "mine", "digest": self.digest}, {}, {"digest": None},
                        {"digest": status_line._digest("other")}):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    self.conn.handle("statusline.run", bad)
            # Something else wrote the file.
            for text in ('{"command": "other"}', "[]", "{", '{"command": 1}', ""):
                kept.write_text(text)
                with self.subTest(text=text), self.assertRaisesRegex(ValueError, "changed outside Settings"):
                    self.conn.handle("statusline.run", {"digest": self.digest})
            run.assert_not_called()
            new = Bridge(Mock()).handle("statusline.save", {"command": "other"})["digest"]
            self.conn.handle("statusline.run", {"digest": new})
            self.assertEqual(run.call_args.args[0], "other")
            for bad in ({"command": " "}, {"command": "x" * 2001}, {"command": None}, {}, {"command": "x", "path": "/"}):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    Bridge(Mock()).handle("statusline.save", bad)
            self.assertEqual(Bridge(Mock()).handle("statusline.save", {"command": ""}), {"digest": ""})
            self.assertEqual(list(kept.parent.iterdir()), [])

    def test_a_title_hermes_gives_later_reaches_the_command(self):
        self.conn._dispatch(Event("session.title", "live", {"title": "Fix login"}))
        with patch.object(self.conn.status, "run", return_value={"lines": [], "error": ""}) as run:
            self.conn.handle("statusline.run", {"digest": self.digest, "session_id": "live"})
        self.assertEqual(run.call_args.args[1]["session_name"], "Fix login")

    def test_the_line_uses_the_open_conversation_and_asks_hermes_nothing(self):
        with patch.object(self.conn.status, "run", return_value={"lines": [], "error": ""}) as run:
            self.conn.handle("statusline.run", {"digest": self.digest, "session_id": "live"})
            command, payload = run.call_args.args
            self.assertEqual(command, "mine")
            self.assertEqual((payload["session_id"], payload["cwd"], payload["model"]["id"]),
                             ("stored", str(self.root), "m"))
            self.conn.handle("statusline.run", {"digest": self.digest})
            self.assertIsNone(run.call_args.args[1]["session_id"])
            for bad in ({"session_id": "other"}, {"cwd": "/"}, {"env": {}}):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    self.conn.handle("statusline.run", {"digest": self.digest, **bad})
        self.client.call.assert_not_called()
        self.assertNotIn("sk-secret", self.conn.status._env.values())


if __name__ == "__main__":
    unittest.main()
