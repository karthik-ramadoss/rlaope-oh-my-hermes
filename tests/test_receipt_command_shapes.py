"""A test run keeps its receipt in ordinary shell shapes, and a hidden failure never earns one."""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from omh.plugin_bundle.omh import turn_truth

PASSING = "import unittest\nclass T(unittest.TestCase):\n    def test_it(self):\n        pass\n"
FAILING = PASSING.replace("pass\n", "self.fail('x')\n")
SKIPPED = PASSING.replace("pass\n", "self.skipTest('x')\n")
EMPTY = "import unittest\n"
XFAIL = FAILING.replace("    def test_it", "    @unittest.expectedFailure\n    def test_it")

# {run} is the test command.
SHAPES = (
    "P=/x; {run}",
    "P=/x\n{run}",
    "cd .\n{run}",
    "cd .; {run}",
    "set -e\ncd .\n{run}",
    "set -e; {run}",
    "git --version; {run}",
    "{run} 2>&1 | tail -5",
    "{run} 2>&1 | tail -n 3",
    "cd . && {run} 2>&1 | tail -5",
    "{run} 2>&1; echo done",
    "{run} 2>&1\necho done",
    "{run} 2>&1 | tail -5; echo \"exit=$?\"",
    "PY={py}\n$PY -m unittest test_case 2>&1; echo \"unittest_exit=$?\"",
    "export PY={py}; \"$PY\" -B -m unittest test_case 2>&1 | tail -n 5",
    "{py} -B -u -m unittest test_case",
    "{run} > t.log 2>&1; echo \"test_rc=$?\"; tail -n 5 t.log",
    "{run} 2>&1; {py} --version",
)
# The runner is hidden, may not have run, or another command could have printed the summary.
NEVER = (
    "{run} || true",
    "{run} 2>&1 | head -2",
    "{run} 2>&1 | grep Ran",
    "{run} >/dev/null 2>&1; echo OK",
    "{run} 2>&1 | tail -0; echo done",
    "{run} &\necho done",
    "exit 0\n{run}",
    "echo \"{run}\"; echo done",
    "cat <<EOF\n{run}\nEOF",
    "{run} > t.log 2>&1; echo done",
    "{run} > t.log 2>&1; tail -n 1 t.log",
    "$PY -m unittest test_case; echo done",
    "{run} 2>/dev/null",
    "PYTEST_ADDOPTS=--collect-only {py} -B -m pytest -q test_case.py",
    "{py} -B -m pytest --setup-only test_case.py",
    # Each of these once earned a receipt for a failed or unrun runner.
    "mkdir -p sub; {run} > t.log 2>&1; cd sub; tail -n 3 t.log",
    "{run} > 1t.log 2>&1; tail -n 3 t.log",
    "LOG=a.log; {run} > $LOG 2>&1; LOG=b.log; tail -n 3 $LOG",
    "command {run}; {run} >/dev/null 2>&1; echo $?; tail -n 3 /dev/null",
    "{run} >/dev/null 2>&1; printf '1 passed in 0.01s\\n'",
    "{run} >/dev/null 2>&1; echo '1 passed in 0.01s'",
    "false && {run} > t.log 2>&1; tail -n 3 t.log",
    ". ./stop.sh; {run}",
    "source ./stop.sh; {run}",
    "builtin exit 0; {run}",
    "PY={py}; PY=true; $PY -m unittest test_case; echo done",
    "{run} --help; echo done",
    "PYTEST_ADDOPTS=--collect-only {run}; echo done",
    "{py} -m pytest --version; echo done",
    "{py} -m pytest --setup-only test_case.py; echo done",
    "{py} -m pytest -qq -s --tb=no --no-summary test_case.py 2>&1 | tail -n 5",
    "{run}; echo 'Ran 1 test in 0s'; echo; echo OK",
    "{run} 2>&1 | tail -n 3 0",
    "{run} > ro.log 2>&1; tail -n 3 ro.log",
    "{run} > t.log 2>&1; cat b.log t.log",
    "trap 'exit 0' EXIT && {run}",
    "{run} >/dev/null 2>&1 && echo done",
    "{run} > t.log 2>&1 && echo done",
    "echo $'it\\'s' # ' && {run}",
    ". ./stop.sh && {run}",
    "eval exit 0 && {run}",
    "F=--collect-only && {py} -m pytest -q $F test_case.py",
    "export PYTEST_ADDOPTS=--collect-only && {py} -B -m pytest -q test_case.py",
    "{py} -B -m pytest -q -o addopts=--collect-only test_case.py",
)


@unittest.skipIf(os.name == "nt" or shutil.which("bash") is None, "needs bash on a POSIX host")
class ReceiptCommandShapeTests(unittest.TestCase):
    def _receipts(self, body: str, shape: str) -> tuple:
        turn_truth.reset_for_tests()
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "test_case.py").write_text(body)
            Path(tmp, "stop.sh").write_text("exit 0\n")
            # A stale passing log, for the shapes that read the wrong file.
            Path(tmp, "ro.log").write_text("Ran 1 test in 0.001s\n\nOK\n")
            Path(tmp, "ro.log").chmod(0o444)
            Path(tmp, "0").write_text("Ran 1 test in 0.001s\n\nOK\n")
            for log in ("t.log", "b.log"):
                Path(tmp, log).write_text("Ran 1 test in 0.001s\n\nOK\n")
            py = shlex.quote(sys.executable)
            command = shape.format(py=py, run=f"{py} -m unittest test_case")
            done = subprocess.run(["bash", "-c", command], cwd=tmp, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, timeout=60)
        turn_truth.record_tool({
            "session_id": "s", "turn_id": "t", "tool_name": "terminal", "args": {"command": command},
            "result": json.dumps({"output": done.stdout, "exit_code": done.returncode}), "status": "ok",
        })
        truth = turn_truth.get("s", "t")
        return tuple(r for r in truth.receipts.test_checks if r.exit_code == 0) if truth else ()

    def test_passing_run_earns_a_receipt(self) -> None:
        for shape in SHAPES:
            with self.subTest(shape=shape):
                self.assertTrue(self._receipts(PASSING, shape))

    def test_failed_zero_or_skipped_run_earns_none(self) -> None:
        for body in (FAILING, EMPTY, SKIPPED, XFAIL):
            for shape in SHAPES + NEVER:
                with self.subTest(body=body, shape=shape):
                    self.assertEqual(self._receipts(body, shape), ())

    def test_hidden_or_unrun_runner_earns_none(self) -> None:
        for shape in NEVER:
            with self.subTest(shape=shape):
                self.assertEqual(self._receipts(PASSING, shape), ())

    def test_one_visible_pass_does_not_cover_a_second_hidden_run(self) -> None:
        shape = "{run} 2>&1; {run} 2>&1 | tail -0; echo done"
        self.assertEqual(self._receipts(PASSING, shape), ())


def _recorded(command: str, output: str) -> bool:
    turn_truth.reset_for_tests()
    turn_truth.record_tool({"session_id": "s", "turn_id": "t", "tool_name": "terminal", "args": {"command": command},
                            "result": json.dumps({"output": output, "exit_code": 0}), "status": "ok"})
    truth = turn_truth.get("s", "t")
    return bool(truth and any(r.exit_code == 0 for r in truth.receipts.test_checks))


class RecordedOutputTests(unittest.TestCase):
    """Runners this suite does not install: what each one printed."""

    def test_pytest(self) -> None:
        bar = " " * 68
        for command, output, expected in (
            ("python3 -m pytest -qq test_case.py", f".{bar}[100%]\n", True),
            ("python3 -m pytest -qq test_case.py", f"s{bar}[100%]\n", False),
            ("python3 -m pytest test_case.py", f"test_case.py x  [100%]\n\n{'=' * 30} 1 xfailed in 0.01s {'=' * 30}\n", False),
            ('python3 -m pytest -q test_case.py; echo "exit $?"',
             ".\n!!!!!!!!!! _pytest.outcomes.Exit: down !!!!!!!!!!\n1 passed in 0.07s\nexit 2\n", False),
            ("python3 -m pytest -q test_case.py 2>&1 | tail -5",
             ".\n!!!!!!!!!! _pytest.outcomes.Exit: down !!!!!!!!!!\n1 passed in 0.07s\n", False),
            # A log file hides whether any test ran, and an exit code of 0 does not say.
            ("pytest -q > out.txt", "", False),
            ("pytest -q 2> err.txt", "3 passed in 0.1s\n", True),
            ("python3 -m unittest > out.txt", "", False),
        ):
            with self.subTest(command=command, output=output):
                self.assertEqual(_recorded(command, output), expected)

    def test_windows_interpreters(self) -> None:
        for command in ("python.exe -m unittest test_case", "'C:\\Python312\\python.exe' -m unittest test_case",
                        "'C:\\Python312\\python.exe' -m unittest test_case 2>&1 | tail -5",
                        "P=/x; 'C:\\Python312\\python.exe' -m unittest test_case",
                        "PY='C:\\Python312\\python.exe'\n\"$PY\" -m unittest test_case 2>&1"):
            with self.subTest(command=command):
                self.assertTrue(_recorded(command, ".\n-----\nRan 1 test in 0.001s\n\nOK\n"))
                self.assertFalse(_recorded(command, "F\n-----\nRan 1 test in 0.001s\n\nFAILED (failures=1)\n"))

    def test_runners_that_count_in_their_own_words(self) -> None:
        for command, output in (
            ("rspec", "....\n\nFinished in 0.1 seconds\n4 examples, 0 failures\n"),
            ("mix test", "....\nFinished in 0.1 seconds\n4 tests, 0 failures\n"),
            ("npm test", "> a@1.0.0 test\n> karma start --single-run\nExecuted 12 of 12 SUCCESS (0.1 secs)\n"),
            ("npm test --silent", "PASS a.test.js\nTests:       5 passed, 5 total\n"),
        ):
            with self.subTest(command=command):
                self.assertTrue(_recorded(command, output))


class ForeignRunnerZeroTests(unittest.TestCase):
    def test_a_cargo_or_ctest_run_that_ran_nothing_earns_no_receipt(self) -> None:
        for command, output in (
            ("cargo test", "running 0 tests\n\ntest result: ok. 0 passed; 0 failed; 0 ignored"),
            ("ctest -N", "Test #1: a\n\nTotal Tests: 1"),
        ):
            self.assertFalse(_recorded(command, output), command)


if __name__ == "__main__":
    unittest.main()


class WindowsOutputTests(unittest.TestCase):
    """What a runner prints on Windows, with its path and its line ends. No shell is needed."""

    def _proves(self, shape: str, *lines: str) -> bool:
        py = r"'C:\hostedtoolcache\windows\Python\3.12.10\x64\python.exe'"
        turn_truth.reset_for_tests()
        turn_truth.record_tool({
            "session_id": "s", "turn_id": "t", "tool_name": "terminal",
            "args": {"command": shape.format(py=py, run=f"{py} -m unittest test_case")},
            "result": json.dumps({"output": "\r\n".join((*lines, "")), "exit_code": 0}), "status": "ok",
        })
        truth = turn_truth.get("s", "t")
        return bool(truth and any(r.exit_code == 0 for r in truth.receipts.test_checks))

    def test_a_pass_is_read_and_a_failure_is_not(self) -> None:
        for shape in SHAPES:
            shown = [f"{name}=0" for name in re.findall(r'echo "(\w+)=\$\?"', shape)]
            before, after = (shown, []) if shape.endswith("t.log") else ([], shown)
            with self.subTest(shape=shape):
                self.assertTrue(self._proves(shape, *before, ".", "-" * 70, "Ran 1 test in 0.000s", "", "OK", *after))
                for end in (("Ran 1 test in 0.000s", "", "FAILED (failures=1)"), ("Ran 0 tests in 0.000s", "", "OK"),
                            ("Ran 1 test in 0.000s", "", "OK (skipped=1)")):
                    self.assertFalse(self._proves(shape, *before, *end, *after), end)
