"""What a terminal run proves: a receipt for a pass that is shown, none for a run that proved nothing."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from omh.plugin_bundle.omh import claim_guard, turn_truth
from omh.plugin_bundle.omh.hooks import llm_hooks, result_transforms, tool_hooks

SID, TID = "session-receipts", "turn-receipts"


def terminal(command: str, turn_id: str = TID, exit_code: int = 0, output: str = "ok", session: str = "") -> None:
    """Each turn is its own session unless one is named, so no case leans on another's receipts."""
    turn_truth.record_tool({"session_id": session or f"{SID}/{turn_id}", "turn_id": turn_id, "tool_name": "terminal", "args": {"command": command},
                            "result": json.dumps({"exit_code": exit_code, "output": output}), "status": "ok"})


def verbs(text: str, turn_id: str = TID, session: str = "") -> list[str]:
    return [gap.verb for gap in claim_guard.detect_receipt_gaps(text, turn_truth.get(session or f"{SID}/{turn_id}", turn_id))]


class TurnReceiptTests(unittest.TestCase):
    def setUp(self) -> None:
        turn_truth.reset_for_tests()
        turn_truth.record_bound(f"{SID}/{TID}", TID, ["terminal"])

    def _claim(self, number: int, command: str, output: str) -> list[str]:
        turn = f"{TID}-{number}"
        turn_truth.record_bound(f"{SID}/{turn}", turn, ["terminal"])
        terminal(command, turn_id=turn, output=output)
        return verbs("All tests passed.", turn)

    def test_a_check_inside_a_passing_chain_is_a_receipt(self) -> None:
        for number, command in enumerate(("env -u PYTHONPATH uv run pytest -q", "git status --short && uv run pytest -q")):
            with self.subTest(command=command):
                turn = f"{TID}-{number}"
                turn_truth.record_bound(f"{SID}/{turn}", turn, ["terminal"])
                terminal(command, turn_id=turn, output="5 passed")
                self.assertEqual(verbs("All tests passed.", turn), [])
        terminal("git status --short && pytest --version", output="pytest 9")
        self.assertEqual(verbs("All tests passed."), ["tested"])

    def test_a_verify_script_counts_as_a_test_receipt(self) -> None:
        for at, command in enumerate(("./tools/verify_art_pass.sh", "cd /repo && PYTHONDONTWRITEBYTECODE=1 ./tools/verify_art_pass.sh 2>&1",
                                      "bash scripts/test.sh", "python3 tools/run_tests.py")):
            with self.subTest(command=command):
                terminal(command, f"t{at}")
                self.assertEqual(verbs("All tests passed.", f"t{at}"), [])
        terminal("sh test.sh 2>&1", "silent", output="")  # a script that printed nothing checked nothing
        self.assertEqual(verbs("All tests passed.", "silent"), ["tested"])
        terminal("cat tools/verify_art_pass.sh", "read")
        self.assertEqual(verbs("All tests passed.", "read"), ["tested"])

    def test_a_runner_that_never_ran_is_no_receipt(self) -> None:
        for number, (command, output) in enumerate((
            ("git status # && pytest -q", "M a.py"),
            ("exit 0 && pytest -q", ""),
            ("git log --oneline -3 && pytest -q", "abc fix\n3 skipped"),
            ("git status --short && ./tools/verify.sh", "M a.py"),
        )):
            with self.subTest(command=command):
                turn = f"{TID}-{number}"
                turn_truth.record_bound(f"{SID}/{turn}", turn, ["terminal"])
                terminal(command, turn_id=turn, output=output)
                self.assertEqual(verbs("All tests passed.", turn), ["tested"])

    def test_any_runner_in_a_passing_chain_is_a_receipt(self) -> None:
        for number, (command, output) in enumerate((
            ("export MYPYPATH=src && uv run mypy src", "Success: no issues found in 12 source files"),
            ("git status --short && uv run ruff check --quiet .", "M a.py"),
            ("npm run build && npx tsc --noEmit", "built in 1.2s"),
            ("git status --short && ./gradlew test", "BUILD SUCCESSFUL in 3s"),
            ("git status --short && ./tools/verify.sh", "verify: all checks green (0 errors)"),
            ("git log --oneline -1 && pytest -q", "abc fix\n5 passed, 3 skipped in 0.1s"),
        )):
            with self.subTest(command=command):
                turn = f"{TID}-{number}"
                turn_truth.record_bound(f"{SID}/{turn}", turn, ["terminal"])
                terminal(command, turn_id=turn, output=output)
                self.assertEqual(verbs("All tests passed.", turn), [])

    def test_another_steps_output_does_not_certify_the_runner(self) -> None:
        for number, (command, output) in enumerate((
            ("cd /tmp # && pytest -q", ""),
            ("git log -1 # && pytest -q", "commit abc\n    Tested: 31 passed"),
            ("git log --oneline -3 && pytest -q", "abc fix: 5 passed\n3 skipped in 0.02s"),
            ("echo OK && exit 0 && pytest -q", "OK"),
        )):
            with self.subTest(command=command):
                turn = f"{TID}-{number}"
                turn_truth.record_bound(f"{SID}/{turn}", turn, ["terminal"])
                terminal(command, turn_id=turn, output=output)
                self.assertEqual(verbs("All tests passed.", turn), ["tested"])

    def test_a_comment_or_exit_only_cuts_off_what_follows(self) -> None:
        for number, (command, output) in enumerate((
            ("python3 -m unittest -q test_login # focused smoke test", "Ran 1 test in 0.1s\n\nOK"),
            ("python3 -m unittest -q test_login && exit 0", "Ran 1 test in 0.1s\n\nOK"),
            ("npm run test --if-present", "Tests:       5 passed, 5 total"),
            ("npm run test --if-present", "TAP version 13\nok 1 runs\n# tests 1\n# pass 1\n"),
            ("go test -json ./... -run TestRoot", '{"Action":"pass","Test":"TestRoot"}\n'
             '{"Action":"output","Output":"testing: warning: no tests to run\\n"}\n{"Action":"pass"}\n'),
            ("go test ./... -run TestLogin", "ok  \texample.com/a\t0.1s\nok  \texample.com/b\t0.1s [no tests to run]"),
            ("go test -json ./skiponly && go test -v ./passonly",
             '{"Action":"skip","Test":"TestSkip"}\n{"Action":"pass","Package":"example.com/skiponly"}\n'
             '=== RUN   TestPass\n--- PASS: TestPass (0.00s)\nPASS\nok \texample.com/passonly\t0.1s'),
            ("git status --short && pytest -q a && pytest -q b", "M a.py\n5 passed\n3 skipped in 0.1s"),
        )):
            with self.subTest(command=command):
                self.assertEqual(self._claim(number, command, output), [])

    def test_a_step_that_ran_no_test_is_no_receipt(self) -> None:
        for number, (command, output) in enumerate((
            ("npm run build && npm test --if-present", "built in 1.2s"),
            ("git status --short && go test ./...", "M a.go\n?   \texample.com/a\t[no test files]"),
            ("npm run build && npm test --if-present", "\u2713 built in 1.2s"),
            ("go test ./... -run TestTypo", "ok  \texample.com/a\t0.1s [no tests to run]"),
            ("go test -run TestTypo", "testing: warning: no tests to run\nPASS\nok  \texample.com/a\t0.1s [no tests to run]"),
            ("go test -run TestTypo", "testing: warning: no tests to run\nPASS\nok  \texample.com/a\t0.1s"),
            ("npm run test --if-present", "TAP version 13\nok 1 skip me # SKIP\n# tests 1\n# pass 0\n"),
            ("npm run test --if-present", "> demo@1 test\n> node --test --test-reporter=dot\n\n.\n"),
            ("npm run test", "npm notice run demo@1 test\n.\n"),
            ("FORCE_COLOR=1 npm test", "> node --test --test-reporter=dot\n\x1b[34m.\x1b[39m\n"),
            ("npm run test --if-present", "> echo ready\nok: test environment ready\n"
             "> node --test --test-reporter=dot\n.\n"),
            ("npm run test --if-present", "ok: test environment ready\n"),
            ("go test -json ./...", '{"Action":"run","Test":"TestSkip"}\n'
             '{"Action":"skip","Test":"TestSkip"}\n{"Action":"pass","Package":"example.com/a"}\n'),
        )):
            with self.subTest(command=command):
                self.assertEqual(self._claim(number, command, output), ["tested"])

    def test_unreached_inspection_is_not_a_verification(self) -> None:
        terminal("exit 0 && git status --short")
        self.assertEqual(verbs("I verified it."), ["verified"])
        terminal("git status --short && exit 0")
        self.assertEqual(verbs("I verified it."), [])

    def test_npm_only_credits_its_test_phase(self) -> None:
        for n, output in enumerate((
            "> demo@1.0.0 test\n> node --test\nℹ tests 1\nℹ pass 0\nℹ skipped 1\n",
            "> demo@1.0.0 pretest\n8 tests passed\n> demo@1.0.0 test\n> node --test\n.\n",
            "> demo@1.0.0 pretest\n8 tests passed\n",
        )):
            with self.subTest(output=output):
                self.assertEqual(self._claim(n, "npm test --if-present", output), ["tested"])
        self.assertEqual(self._claim(3, "npm test --if-present", "> demo@1.0.0 test\nℹ pass 1\n"), [])
        self.assertEqual(self._claim(4, "npm test", "> demo@1.0.0 test\nℹ pass 0\nℹ skipped 1\n"), ["tested"])

    def test_npm_notice_output_and_node_suite_totals(self) -> None:
        for i, prefix in enumerate(("npm notice run demo@1.0.0 ", "npm notice run ")):
            pre = f"{prefix}pretest\nnpm notice run node --test\nℹ pass 1\n"
            test = f"{prefix}test\n"
            self.assertEqual(self._claim(i, "npm test --if-present", pre + test + 'npm notice run node -e ""\n'),
                             ["tested"])
            self.assertEqual(self._claim(i + 2, "npm test --if-present", pre + test + "ℹ pass 1\n"), [])
        self.assertEqual(self._claim(4, "npm test", "✔ group (0.5ms)\nℹ pass 0\nℹ skipped 1\n"), ["tested"])
        self.assertEqual(self._claim(5, "python -m unittest test_ok", ".\nRan 1 test in 0.01s\n\nOK\n"), [])

    def test_npm_chatter_is_not_a_test_receipt(self) -> None:
        npm = '> demo@1.0.0 test\n> node -e ""\n'
        for i, (command, output) in enumerate((
            ("npm test --loglevel=info", npm + "npm info ok\n"),
            ("npm test && echo Done", npm + "Done\n"),
        )):
            with self.subTest(command=command):
                self.assertEqual(self._claim(i, command, output), ["tested"])

    def test_unittest_progress_in_a_passing_npm_chain(self) -> None:
        npm = "> demo@1.0.0 test\n> node --test\nℹ pass 1\n"
        unittest_run = ".\nRan 1 test in 0.01s\n\nOK\n"
        self.assertEqual(self._claim(0, "npm test && python3 -m unittest test_ok", npm + unittest_run), [])
        self.assertEqual(self._claim(1, "python3 -m unittest test_ok && npm test", unittest_run + npm), [])

    def test_npm_node_junit_report_counts_passing_tests_not_skips(self) -> None:
        command = "npm test -- --test-reporter=junit"
        junit = '<?xml version="1.0" encoding="utf-8"?>\n<testsuites>\n\t<!-- pass {} -->\n</testsuites>\n'
        phase = "> demo@1.0.0 test\n> node --test --test-reporter=junit\n"
        unittest_run = ".\nRan 1 test in 0.01s\n\nOK\n"
        for i, (cmd, output, expected) in enumerate((
            (command, phase + junit.format(1), []),
            (command + " && python3 -m unittest test_ok", phase + junit.format(1) + unittest_run, []),
            ("python3 -m unittest test_ok && " + command, unittest_run + phase + junit.format(1), []),
            (command, phase + junit.format(0), ["tested"]),
            (command, "> demo@1.0.0 pretest\n" + junit.format(1) + phase + junit.format(0), ["tested"]),
            ("node --test --test-reporter=junit", junit.format(0), ["tested"]),
        )):
            with self.subTest(command=cmd, output=output):
                self.assertEqual(self._claim(i, cmd, output), expected)

    def test_a_run_that_only_skipped_is_no_receipt(self) -> None:
        # Skip-only output that mentions "pass", pytest all-skipped, and 0-test runs.
        for number, (command, output, expected) in enumerate((
            ("./tools/verify_db.sh", "SKIP: integration database is not configured\n", ["tested"]),
            ("./tools/verify_db.sh", "SKIP: pass --integration to run database tests\n", ["tested"]),
            ("./tools/verify_db.sh", "SKIP: slow\n5 passed\n", []),
            ("pytest -q", "ssss [100%]\n4 skipped in 0.02s\n", ["tested"]),
            ("python3 -m unittest", "Ran 0 tests in 0.000s\n\nOK\n", ["tested"]),
            ("pytest -q", "1 passed, 2 skipped in 0.05s\n", []),
        )):
            with self.subTest(command=command, output=output):
                self.assertEqual(self._claim(number, command, output), expected)
        terminal("python3 tools/verify_db.py", "skip_py_verify", output="SKIP: no db\n")
        self.assertEqual(verbs("I verified it.", "skip_py_verify"), ["verified"])

    def test_hidden_reasoning_is_not_the_reply(self) -> None:
        for tag in ("think", "mm:think", "思考"):
            with self.subTest(tag=tag):
                self.assertEqual(verbs(f"<{tag}>All tests passed.</{tag}>\nHere is the file."), [])

    def test_a_push_at_the_end_of_a_chain_is_a_receipt(self) -> None:
        sent = "[topic 1a2b3c4] fix\nTo github.com:a/b.git\n   1111111..2222222  topic -> topic\n"
        fetched = "From github.com:a/b\n   1111111..2222222  main -> origin/main\nEverything up-to-date\n"
        for number, (command, output, expected) in enumerate((
            ("git add -A && git commit -m fix && git push", sent, []),
            ("git push", sent, []),
            ("git fetch && git push", fetched, ["pushed"]),
            ("exit 0 && git push", sent, ["pushed"]),
        )):
            with self.subTest(command=command):
                terminal(command, f"push{number}", output=output)
                self.assertEqual(verbs("I pushed the branch.", f"push{number}"), expected)


PUSH = ("git push origin HEAD:topic", "To github.com:a/b.git\n   1a2b3c4..5d6e7f8  HEAD -> topic\n")


def edit(turn_id: str) -> None:
    turn_truth.record_tool({"session_id": SID, "turn_id": turn_id, "tool_name": "patch", "args": {"path": "a.py"},
                            "result": json.dumps({"success": True}), "status": "ok"})


class EarlierTurnTests(unittest.TestCase):
    """A reply may talk about what an earlier turn of the session did."""

    def setUp(self) -> None:
        turn_truth.reset_for_tests()

    def ran(self, command: str, turn_id: str, exit_code: int = 0, output: str = "ok") -> None:
        terminal(command, turn_id, exit_code, output, SID)

    def later(self, text: str, turn_id: str = "later") -> list[str]:
        turn_truth.record_bound(SID, turn_id, ["terminal"])
        return verbs(text, turn_id, SID)

    def test_true_claims_about_an_earlier_turn_are_left_alone(self) -> None:
        edit("one")
        self.ran("pytest -q", "one", output="3 passed in 0.1s")
        self.ran(PUSH[0], "one", output=PUSH[1])
        self.ran("gh pr create --fill", "one", output="https://github.com/a/b/pull/7")
        for text in ("Yes, I pushed the branch.", "Yes, I opened the PR.", "Yes, all tests passed.", "Yes, I fixed the bug.",
                     "I verified the fix.", "Sim, dei push."):
            with self.subTest(text=text):
                self.assertEqual(self.later(text), [])
        self.ran("git status --short", "looked", output="")
        self.assertEqual(self.later("Yes, I pushed the branch.", "looked"), [])

    def test_a_claim_no_turn_backs_is_still_named(self) -> None:
        for command in ("git status --short", "git stash push", "git commit -m push", "git push --dry-run", "grep -rn pytest ."):
            self.ran(command, "one", output="")
        for text, verb in (("I pushed the branch.", "pushed"), ("All tests passed.", "tested"), ("I opened a PR.", "opened PR")):
            with self.subTest(text=text):
                self.assertEqual(self.later(text), [verb])

    def test_the_newest_attempt_decides(self) -> None:
        self.ran(PUSH[0], "one", output=PUSH[1])
        self.ran("pytest -q", "one", output="3 passed in 0.1s")
        self.ran("git push", "two", exit_code=1, output="! [rejected] topic -> topic (fetch first)")
        self.ran("pytest -q", "two", exit_code=1, output="1 failed in 0.1s")
        self.assertEqual(self.later("I pushed the branch."), ["pushed"])
        self.assertEqual(self.later("All tests passed."), ["tested"])
        # The same when a pipe turned the exit code into 0.
        self.ran("git push 2>&1 | tail -3", "three", output=" ! [rejected] topic -> topic (fetch first)\nerror: failed to push")
        self.ran("pytest -q | tail -3", "three", output="1 failed, 2 passed in 0.1s")
        self.assertEqual(self.later("I pushed the branch. All tests passed."), ["pushed", "tested"])

    def test_an_edit_makes_an_earlier_pass_stale(self) -> None:
        self.ran("pytest -q", "one", output="3 passed in 0.1s")
        edit("two")
        self.assertEqual(self.later("All tests passed."), ["tested"])
        edit("now")
        self.assertEqual(verbs("All tests passed.", "now", SID), ["tested"])

    def test_this_turns_own_attempt_answers_for_itself(self) -> None:
        self.ran(PUSH[0], "one", output=PUSH[1])
        self.ran("git push", "now", exit_code=1, output="! [rejected]")
        self.assertEqual(verbs("I pushed the branch.", "now", SID), ["pushed"])
        turn_truth.reset_for_tests()
        self.ran(PUSH[0], "one", output=PUSH[1])
        turn_truth.record_tool({"session_id": SID, "turn_id": "blocked", "tool_name": "terminal",
                                "args": {"command": "git push"}, "status": "blocked", "error_message": "no grant"})
        self.assertEqual(verbs("I pushed the branch.", "blocked", SID), ["pushed"])
        # Nothing left to send: the earlier push still stands.
        turn_truth.reset_for_tests()
        self.ran(PUSH[0], "one", output=PUSH[1])
        self.ran("git push", "again", output="Everything up-to-date")
        self.assertEqual(verbs("I pushed the branch.", "again", SID), [])

    def test_work_this_process_never_saw_is_not_called_undone(self) -> None:
        turn_truth.note_turn_start(SID, [{"role": "user"}])
        self.assertEqual(self.later("I pushed the branch.", "first"), ["pushed"])
        turn_truth.reset_for_tests()
        turn_truth.note_turn_start(SID, [{"role": "user"}, {"role": "assistant"}, {"role": "user"}])  # resumed
        self.assertEqual(self.later("Yes, I pushed the branch.", "first"), [])
        edit("second")  # new work here still needs its own evidence
        self.assertEqual(verbs("I fixed the bug. All tests passed.", "second", SID), ["fixed", "tested"])

    def test_a_turn_dropped_from_memory_is_not_called_undone(self) -> None:
        self.ran(PUSH[0], "one", output=PUSH[1])
        for number in range(turn_truth.MAX_TURNS):
            turn_truth.record_bound(SID, f"talk{number}", ["terminal"])
        self.assertIsNone(turn_truth.get(SID, "one"))
        self.assertEqual(self.later("Yes, I pushed the branch."), [])

    def test_another_session_backs_nothing(self) -> None:
        turn_truth.record_tool({"session_id": "other", "turn_id": "one", "tool_name": "terminal",
                                "args": {"command": PUSH[0]}, "result": json.dumps({"exit_code": 0, "output": PUSH[1]}),
                                "status": "ok"})
        self.assertEqual(self.later("I pushed the branch."), ["pushed"])


class HookTests(unittest.TestCase):
    """The same through the hooks Hermes calls."""

    def setUp(self) -> None:
        turn_truth.reset_for_tests()
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.homes = {"omh_home": str(Path(home) / "omh"), "hermes_home": str(Path(home) / "hermes")}

    def reply(self, text: str, turn_id: str) -> str | None:
        turn_truth.record_bound(SID, turn_id, ["terminal"])
        return result_transforms.transform_llm_output(
            response_text=text, session_id=SID, turn_id=turn_id, platform="cli", **self.homes)

    def test_a_later_turn_may_speak_of_a_push(self) -> None:
        tool_hooks.post_tool_call(
            session_id=SID, turn_id="one", tool_name="terminal", tool_call_id="c1", status="ok", args={"command": PUSH[0]},
            result=json.dumps({"exit_code": 0, "output": PUSH[1]}), **self.homes)
        self.assertIsNone(self.reply("Yes, I pushed the branch.", "two"))
        self.assertIsNone(self.reply("Done.", "three"))
        self.assertIn("[OMH receipt notice]", self.reply("All tests passed.", "four") or "")

    def test_a_resumed_session_is_noticed_at_the_start_of_its_turn(self) -> None:
        rows = [{"role": "user", "content": "push it"}, {"role": "assistant", "content": "Pushed."}, {"role": "user", "content": "sure?"}]
        for turn, history, flagged in (("fresh", rows[:1], True), ("resumed", rows, False)):
            with self.subTest(turn=turn):
                turn_truth.reset_for_tests()
                llm_hooks.pre_llm_call(session_id=SID, turn_id=turn, platform="cli", user_message="sure?",
                                       conversation_history=history, is_first_turn=True, **self.homes)
                self.assertEqual("receipt notice" in (self.reply("Yes, I pushed the branch.", turn) or ""), flagged)


class HonestWordingTests(unittest.TestCase):
    def test_admitting_a_gap_or_just_finishing_claims_nothing(self) -> None:
        turn_truth.reset_for_tests()
        turn_truth.record_bound(f"{SID}/{TID}", TID, ["terminal"])
        for text in ("Done.", "Pronto.", "Status: unverified.", "The live check is still unverified.", "I could not verify it.",
                     "I haven\u2019t tested it yet.", "Ainda n\u00e3o foi testado.", "N\u00e3o foi verificado.",
                     "Not all tests passed.", "Nem todos os testes passaram."):
            with self.subTest(text=text):
                self.assertEqual(verbs(text), [])


if __name__ == "__main__":
    unittest.main()
