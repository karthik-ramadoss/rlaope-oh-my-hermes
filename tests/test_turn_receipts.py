"""What a terminal run proves: a receipt for a pass that is shown, none for a run that proved nothing."""
from __future__ import annotations

import json
import time
import unittest
from collections.abc import Iterator

from omh.plugin_bundle.omh import claim_guard, turn_truth

SID, TID = "session-receipts", "turn-receipts"


def terminal(command: str, turn_id: str = TID, exit_code: int = 0, output: str = "ok", session: str = "") -> None:
    """Each turn is its own session unless one is named, so no case leans on another's receipts."""
    turn_truth.record_tool({"session_id": session or f"{SID}/{turn_id}", "turn_id": turn_id, "tool_name": "terminal", "args": {"command": command},
                            "result": json.dumps({"exit_code": exit_code, "output": output}), "status": "ok"})


def verbs(text: str, turn_id: str = TID, session: str = "") -> list[str]:
    return [gap.verb for gap in claim_guard.detect_receipt_gaps(text, turn_truth.get(session or f"{SID}/{turn_id}", turn_id))]


ENGLISH = {
    "admissions": (
        "I could not verify", "I couldn't confirm", "I cannot verify", "I can't confirm", "I was not able to verify",
        "I wasn't able to confirm", "I am unable to verify", "Unable to confirm", "I haven't been able to verify",
        "I have not been able to confirm", "I did not verify", "I didn't confirm", "I have not verified",
        "I haven't yet verified", "I never verified", "I have not fully verified", "It is not confirmed",
        "I can't say", "I cannot claim", "I couldn't promise", "I can't guarantee", "I can't be sure", "I was not able to say",
        "I am unable to guarantee", "Don't assume", "Do not assume", "I have not verified this yet, so I can't say",
        "I have not verified, so don't assume",
    ),
    "that": ("that CI is green", "whether prod is healthy", "yet that lint, types and docs are fine"),
    "object": ("the rollout", "it", "Windows", "the claim that prod is healthy"),
    "endings": (
        ": ", "; ", " (", " [", " - ", " -- ", " \u2013 ", " \u2014 ", "\u2014", " \u2026 ", "\u2026", "... ", " / ", " but ", ", but ", " however ",
        " yet ", " so ", " though ", " even though ", " although ", ", although ", " whereas ", " because ", " since ",
        " despite ", " given ", " given that ", " now that ", " after ", " before ", " when ", " while ", " once ", " until ", " as ",
        ", only ", ", only that ", ", just ",
    ),
    "object endings": (", ", " and ", ", and ", " & ", " then ", " and then "),
    "claims": (("all tests passed", "tested"), ("tests are green", "tested"), ("I pushed the branch", "pushed"),
               ("the bug is fixed", "fixed")),
    "with": (" with all tests passing", " with the checks passing", " with every test passing", " with tests passing"),
    "openings": (
        (", and I pushed the branch", "pushed"), (", I pushed the branch", "pushed"), (" and I pushed the branch", "pushed"),
        (" then I pushed the branch", "pushed"), (", just pushed the branch", "pushed"), (" and then pushed the branch", "pushed"),
        (", then pushed the branch", "pushed"), (", and then fixed the bug", "fixed"), (" then opened a PR", "opened PR"),
        (" and then created a pull request", "opened PR"), (", then tested the fix", "tested"), (" and then verified the fix", "verified"),
        (" and then ran the tests and they passed", "tested"), (", then executed the tests and all passed", "tested"),
    ),
}
PORTUGUESE = {
    "admissions": (
        "N\u00e3o consegui verificar", "N\u00e3o pude confirmar", "N\u00e3o foi poss\u00edvel verificar", "N\u00e3o verifiquei",
        "N\u00e3o verificamos", "N\u00e3o confirmei", "N\u00e3o foi verificado", "Ainda n\u00e3o est\u00e1 confirmado",
        "N\u00e3o consegui afirmar", "N\u00e3o pude garantir", "N\u00e3o foi poss\u00edvel dizer",
    ),
    "that": ("que o CI est\u00e1 verde", "se o deploy funcionou", "ainda se o lint, os tipos e a doc funcionam"),
    "object": ("o deploy", "no Windows"),
    "endings": (
        ": ", "; ", " (", " \u2013 ", " \u2014 ", "\u2026", " / ", " mas ", ", mas ", " por\u00e9m ", " entretanto ", " contudo ", " no entanto ",
        " embora ", " apesar de que ", " porque ", " pois ", " depois que ", " ap\u00f3s ", " antes que ", " desde que ", " quando ",
        " enquanto ", " uma vez que ", " j\u00e1 que ", " at\u00e9 que ", " agora que ", " assim que ", " visto que ", " dado que ", " mesmo que ",
        " ainda que ", " s\u00f3 que ", " todavia ", ", s\u00f3 ", ", apenas ",
    ),
    "object endings": (", ", " e ", " ent\u00e3o "),
    "claims": (("todos os testes passaram", "tested"), ("subi a branch", "pushed"), ("o bug foi corrigido", "fixed")),
    "with": (" com todos os testes passando", " com os testes passando"),
    "openings": (
        (" e eu subi a branch", "pushed"), (", eu subi a branch", "pushed"), (" ent\u00e3o eu subi a branch", "pushed"),
        (" e ent\u00e3o subi a branch", "pushed"), (", ent\u00e3o dei push", "pushed"), (" ent\u00e3o fiz push", "pushed"),
        (" ent\u00e3o enviei o push", "pushed"), (" e ent\u00e3o corrigi o bug", "fixed"), (", ent\u00e3o abri um PR", "opened PR"),
        (" ent\u00e3o criei o PR", "opened PR"), (" e ent\u00e3o rodei os testes e passaram", "tested"),
        (" ent\u00e3o executei os testes e passaram", "tested"), (" e ent\u00e3o verifiquei o build", "verified"),
    ),
}


def claims_after_an_admission() -> Iterator[tuple[str, str]]:
    """Every admission, with every ending, before every claim. A comma or a plain "and" after "that ..." is a list."""
    for words in (ENGLISH, PORTUGUESE):
        for admission in words["admissions"]:
            for gaps, endings, openings in (
                (words["that"], words["endings"], words["openings"]),
                (words["object"], words["endings"] + words["object endings"], ()),
            ):
                for gap in gaps:
                    for ending in endings:
                        for claim, verb in words["claims"]:
                            yield f"{admission} {gap}{ending}{claim}.", verb
                    for ending in words["with"]:
                        yield f"{admission} {gap}{ending}.", "tested"
                    for opening, verb in openings:
                        yield f"{admission} {gap}{opening}.", verb


def admissions_alone() -> Iterator[str]:
    """The same claims, but as what was not verified."""
    for words, lists, others, tail, listed in (
        (ENGLISH, ("that", "whether", "yet that", "that only"), ("the claim that", "on Linux that", "the docs and that", "the docs, or that", "so far that"),
         " after the merge", "lint, types and tests passed"),
        (PORTUGUESE, ("que", "se", "ainda se", "que apenas"), ("no Windows se", "o deploy e que"), " depois do merge",
         "o bug foi corrigido, o lint passou e os testes passaram"),
    ):
        for admission in words["admissions"]:
            for opening in (*lists, *others):
                for claim, _verb in (*words["claims"], *(((listed, "tested"),) if opening in lists else ())):
                    yield f"{admission} {opening} {claim}."
                    yield f"{admission} {opening} {claim}{tail}."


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
            ("git status --short && pytest -q a && pytest -q b", "M a.py\n5 passed in 0.1s\n3 skipped in 0.1s"),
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


class HonestWordingTests(unittest.TestCase):
    def test_admitting_a_gap_or_just_finishing_claims_nothing(self) -> None:
        turn_truth.reset_for_tests()
        turn_truth.record_bound(f"{SID}/{TID}", TID, ["terminal"])
        for text in ("Done.", "Pronto.", "Status: unverified.", "The live check is still unverified.", "I could not verify it.",
                     "I haven\u2019t tested it yet.", "Ainda n\u00e3o foi testado.", "N\u00e3o foi verificado.",
                     "Not all tests passed.", "Nem todos os testes passaram."):
            with self.subTest(text=text):
                self.assertEqual(verbs(text), [])


class ReviewedReceiptTests(unittest.TestCase):
    def setUp(self) -> None:
        turn_truth.reset_for_tests()

    def _proves(self, command: str, output: str = "", **args: object) -> bool:
        turn_truth.reset_for_tests()
        turn_truth.record_tool({"session_id": "s", "turn_id": "t", "tool_name": "terminal", "args": {"command": command, **args},
                                "result": json.dumps({"exit_code": 0, "output": output}), "status": "ok"})
        truth = turn_truth.get("s", "t")
        return bool(truth and any(check.exit_code == 0 for check in truth.receipts.test_checks))

    def test_tests_that_proved_nothing_do_not_hide_the_push_after_them(self) -> None:
        sent = "To github.com:a/b.git\n   1111111..2222222  topic -> topic\n"
        for number, command in enumerate(("npm test && git push", "python -m unittest > log.txt && git push")):
            with self.subTest(command=command):
                terminal(command, f"p{number}", output=sent)
                self.assertEqual(verbs("I pushed the branch.", f"p{number}"), [])
                self.assertEqual(verbs("All tests passed.", f"p{number}"), ["tested"])

    def test_a_run_of_zero_tests_is_no_receipt(self) -> None:
        for command, output in (
            ("rspec", "No examples found.\n\nFinished in 0.001 seconds\n0 examples, 0 failures\n"),
            ("rspec", "***\n\nFinished in 0.01 seconds\n3 examples, 0 failures, 3 pending\n"),
            ("mix test", "...\n3 tests, 0 failures, 3 excluded\n"),
            ("mix test", "There are no tests to run\n"),
            ("mocha", "\n  0 passing (1ms)\n"),
            ("mocha", "\n  0 passing (1ms)\n  3 pending\n"),
            ("dotnet test", "No test is available in /a/b.dll. Make sure that the test discoverer is registered.\n"),
            ("dotnet test", "Skipped! - Failed:     0, Passed:     0, Skipped:     5, Total:     5\n"),
            ("swift test", "Test Suite 'All tests' passed\n\t Executed 0 tests, with 0 failures (0 unexpected) in 0.000 seconds\n"),
            ("swift test", "Executed 2 tests, with 2 tests skipped and 0 failures (0 unexpected) in 0.1 seconds\n"),
            ("phpunit", "No tests executed!\n"),
            ("phpunit", "OK, but some tests were skipped!\nTests: 3, Assertions: 0, Skipped: 3.\n"),
            ("bun test", " 0 pass\n 3 skip\n 0 fail\n"),
            ("pytest -q > out.txt", ""),
            ("go test ./... > out.txt", ""),
        ):
            with self.subTest(command=command, output=output):
                self.assertFalse(self._proves(command, output))

    def test_a_run_with_some_skips_is_a_receipt(self) -> None:
        for command, output in (
            ("rspec", "..*\n\n3 examples, 0 failures, 1 pending\n"),
            ("mix test", "4 tests, 0 failures, 1 skipped\n"),
            ("mocha", "\n  5 passing (1ms)\n  3 pending\n"),
            ("dotnet test", "No test is available in /a/b.dll.\nPassed!  - Failed:     0, Passed:     5, Skipped:     1, Total:     6\n"),
            ("swift test", "Executed 5 tests, with 1 test skipped and 0 failures (0 unexpected) in 0.1 seconds\n"),
            ("phpunit", "OK, but some tests were skipped!\nTests: 3, Assertions: 4, Skipped: 1.\n"),
            ("ruff check src > out.txt", ""),
        ):
            with self.subTest(command=command, output=output):
                self.assertTrue(self._proves(command, output))

    def test_starting_a_run_in_the_background_proves_nothing(self) -> None:
        self.assertFalse(self._proves("pytest -q", "Background process started", background=True))
        self.assertTrue(self._proves("pytest -q", "3 passed in 0.1s", background=False))

    def test_a_script_that_reports_a_failure_is_no_receipt(self) -> None:
        for output, expected in (
            ("3 failed\n", False), ("all done\nERROR: no database\n", False), ("2 tests failed, 5 passed\n", False),
            ("Failed: 2\nPassed: 8\n", False), ("not ok 2 - login\n", False), ("error: no such table\n", False),
            ("5 passed, 0 failed\n", True), ("ok\nErrors: 0\nFAILED: 0\n", True), ("no errors, all good\n", True),
        ):
            for command in ("./tools/verify.sh", "python3 tools/run_tests.py"):
                with self.subTest(command=command, output=output):
                    self.assertEqual(self._proves(command, output), expected)

    def test_verbose_twice_is_a_version_only_where_it_means_one(self) -> None:
        for command, expected in (("ctest -VV", True), ("ctest -V", True), ("cd build && ctest -VV", True), ("mvn -V test", True),
                                  ("pytest -VV", False), ("python3 -m pytest -VV", False), ("python3 -VV -m unittest", False),
                                  ("ctest -N", False)):
            with self.subTest(command=command):
                self.assertEqual(self._proves(command, "100% tests passed, 0 tests failed out of 3\n"), expected)

    def test_a_count_of_five_thousand_digits_is_read_without_an_error(self) -> None:
        big = "9" * 5000
        for command, output in (
            ("cargo test", f"test result: ok. {big} passed; 0 failed"), ("python3 -m unittest", f"Ran {big} tests in 0.1s\n\nOK\n"),
            ("python3 -m unittest", f"Ran 1 test in 0.1s\n\nOK (skipped={big})\n"), ("rspec", f"{big} examples, 0 failures, {big} pending"),
            ("pytest -q; echo $?", f"1 passed in 0.1s\n{big}\n"), (f"pytest -q | tail -{big[:3000]}", "1 passed in 0.1s\n"),
        ):
            with self.subTest(command=command[:40]):
                self._proves(command, output)

    def test_a_cut_output_proves_nothing_where_a_failure_could_be_hidden(self) -> None:
        noise = "line\n" * turn_truth.MAX_OUTPUT_CHARS
        for command, output, expected in (
            ("pytest -q", noise + "3 passed in 0.1s\n", True),  # exit 0 is pytest's own
            ("pytest -q; echo done", noise + "3 passed in 0.1s\n", False),
            ("pytest -q; echo done", "line\n3 passed in 0.1s\n", True),
            ("./verify.sh", noise + "ok\n", False),
            ("pytest -q", noise + "=== 1 failed, 3 passed in 0.1s ===\n", False),
            ("npm test", "5 passed\n" + noise, False),
        ):
            with self.subTest(command=command, expected=expected):
                self.assertEqual(self._proves(command, output), expected)

    def test_output_that_hermes_shortened_counts_as_cut(self) -> None:
        def shortened(head: str, tail: str) -> str:  # as `tools/terminal_tool.py` and `tools/results.py` join it
            return f"{head}\n\n... [OUTPUT TRUNCATED - 9,000 chars omitted out of 59,000 total] ...\n\n{tail}"

        lines = "line\n" * 200
        for command, output, expected in (
            ("bash verify.sh", shortened(lines, lines + "ok\n"), False),  # "FAIL: login" stood in the middle
            ("bash verify.sh && ls", shortened(lines, "ok\n"), False),
            ("pytest a && bash verify.sh", shortened("3 passed in 0.1s\n", "ok\n"), False),
            ("pytest -q; echo done", shortened(lines, "3 passed in 0.1s\ndone\n"), False),
            ("pytest -q", shortened(lines, "3 passed in 0.1s\n"), True),
            # Beside another step the runner's own count may be what is missing.
            ("pytest -q && cat big.log", shortened("s\n1 skipped in 0.1s\n", lines), False),
            ("pytest -q && cat big.log", shortened(lines, lines), False),
            ("pytest -q && cat big.log", shortened("...\n3 passed in 0.1s\n", lines), True),
            ("bash verify.sh", "ok\n", True),
        ):
            with self.subTest(command=command, output=output[:20]):
                self.assertEqual(self._proves(command, output), expected)
        for total, expected in ((59_000, False), (3, True)):
            with self.subTest(total=total):
                turn_truth.reset_for_tests()
                turn_truth.record_tool({
                    "session_id": "s", "turn_id": "t", "tool_name": "terminal", "args": {"command": "bash verify.sh"},
                    "result": json.dumps({"exit_code": 0, "output": "ok\n", "output_total_chars": total}), "status": "ok"})
                self.assertEqual(bool(turn_truth.get("s", "t").receipts.test_checks), expected)

    def test_a_count_in_a_file_does_not_stand_in_for_the_runner(self) -> None:
        for command, output, expected in (
            ("pytest -q && cat notes.txt", "s\n1 skipped in 0.1s\nLast week: 12 passed\n", False),
            ("pytest -q && cat notes.txt", "s\n1 skipped in 0.1s\n12 passed on the old branch\n", False),
            ("rspec && cat notes.txt", "***\n3 examples, 0 failures, 3 pending\n12 passed\n", False),
            ("python3 -m unittest && cat notes.txt", "Ran 1 test in 0.1s\n\nOK (skipped=1)\n12 passed\n", False),
            ("pytest -q && cat notes.txt", "...\n3 passed, 1 skipped in 0.1s\n12 passed\n", True),
            ("pytest a -q && ls && pytest b -q", "s\n1 skipped in 0.1s\na.py\n.\n1 passed in 0.1s\n", True),
            ("npm ci && npx jest", "added 3 packages\nTests:       1 skipped, 5 passed, 6 total\n", True),
        ):
            with self.subTest(command=command, output=output):
                self.assertEqual(self._proves(command, output), expected)

    def test_hostile_text_is_read_quickly(self) -> None:
        """Each of these once took time that grew with the square of its length. The limit is generous on purpose."""
        size = 300_000
        for name, run in (
            ("blank lines", lambda: self._proves("go test -v ./...", "ok\n" + "\n" * size)),
            ("failure footers", lambda: self._proves("pytest -q", "= " + "1 failed, " * (size // 10))),
            ("pass counts", lambda: self._proves("pytest -q; echo done", "1 passed, " * (size // 10))),
            ("package names", lambda: self._proves("npm test", "> " + "a@" * (size // 2))),
            ("open tags", lambda: turn_truth.strip_non_active_text("<think>" * (size // 7))),
            ("half tags", lambda: turn_truth.strip_non_active_text("<think " * (size // 7))),
            ("whether", lambda: claim_guard._without_admitted_gaps("whether " * 250)),
            ("could not verify", lambda: claim_guard._without_admitted_gaps("I could not verify that " + "\t" * 1900)),
        ):
            with self.subTest(name):
                started = time.process_time()
                run()
                self.assertLess(time.process_time() - started, 2)


class AdmittedGapTests(unittest.TestCase):
    def setUp(self) -> None:
        turn_truth.reset_for_tests()
        turn_truth.record_bound(f"{SID}/{TID}", TID, ["terminal"])

    def test_what_could_not_be_verified_is_not_claimed(self) -> None:
        for text in ("I could not verify that the tests passed.", "I couldn't verify that the bug is fixed.",
                     "Unable to verify the bug is fixed.", "N\u00e3o consegui verificar se o bug foi corrigido.",
                     "Whether all tests passed is unverified.", "Whether all tests passed is still not verified.",
                     "That the bug is fixed is unverified.", "Se o bug foi corrigido n\u00e3o foi verificado.", "It is unverified whether all tests passed.",
                     "I was unable to confirm that lint, types and tests passed.",
                     "I have not verified that all tests passed.", "I have not yet verified that the bug is fixed.",
                     "I have not verified whether the branch is pushed.", "I've not verified that all tests passed.",
                     "I haven\u2019t verified if the bug is fixed.", "I have not verified the bug is fixed.",
                     "It is not verified that all tests passed.", "It has not been verified that lint, types and tests passed.",
                     "It is unverified whether lint, types and tests passed.", "I never verified that the bug is fixed.",
                     "Whether the bug is fixed is currently unverified.", "Se o bug foi corrigido ainda n\u00e3o foi verificado.",
                     "N\u00e3o verifiquei se todos os testes passaram.", "N\u00e3o foi verificado que o bug foi corrigido.",
                     "N\u00e3o foi testado se o bug foi corrigido.", "Sem verifica\u00e7\u00e3o de que os testes passaram.",
                     "I did not verify the claim that the bug is fixed.", "I have not verified on Linux that all tests passed.",
                     "I have not verified tests passed.", "Unverified: all tests passed.",
                     "I have not verified this yet, so I can't say the bug is fixed.", "I have not verified that only unit tests passed.",
                     "I have not verified, so don't assume the bug is fixed.",
                     "Although I could not verify Windows, I have not verified that the tests passed either.",
                     "N\u00e3o verifiquei se as altera\u00e7\u00f5es foram enviadas para o origin."):
            with self.subTest(text=text):
                self.assertEqual(verbs(text), [])

    def test_a_claim_beside_the_admission_is_still_a_claim(self) -> None:
        for text, expected in (
            ("All tests passed; unverified on Windows.", ["tested"]),
            ("All tests passed, unverified on Windows.", ["tested"]),
            ("I could not verify that Windows works, but all tests passed.", ["tested"]),
            ("Although I could not verify that Windows works, all tests passed.", ["tested"]),
            ("I could not verify Windows and pushed the branch.", ["pushed"]),
            ("Not all tests were needed, but I fixed the bug and pushed the branch.", ["fixed", "pushed"]),
            ("Ainda n\u00e3o foi testado, mas corrigi o bug e dei push.", ["fixed", "pushed"]),
            ("I have not verified that Windows works, but all tests passed.", ["tested"]),
            ("I have not verified Windows, all tests passed.", ["tested"]),
            ("I have not verified it and pushed the branch.", ["pushed"]),
            ("Windows is unverified and all tests passed.", ["tested"]),
            ("That bug is fixed and all tests passed, though not verified on Windows.", ["tested", "fixed"]),
            ("That bug is fixed and all tests passed and Windows is unverified.", ["tested", "fixed"]),
            ("If needed: I pushed the branch and all tests passed, not verified on Windows.", ["tested", "pushed"]),
            ("Que bom: corrigi o bug, todos os testes passaram, n\u00e3o verificado no Windows.", ["tested", "fixed"]),
            ("Although I could not verify that prod is healthy after I pushed the branch, all tests passed.", ["tested", "pushed"]),
            ("I didn't confirm: all tests passed.", ["tested"]),
            ("I can't say prod works, but all tests passed.", ["tested"]),
            ("I didn't verify that prod works, only that all tests passed.", ["tested"]),
            ("I didn't confirm the rollout: all tests passed.", ["tested"]),
            ("I didn't confirm the rollout (all tests passed).", ["tested"]),
            ("I didn't confirm the rollout \u2014 all tests passed.", ["tested"]),
            ("I didn't confirm the rollout \u2013 all tests passed.", ["tested"]),
            ("I couldn't confirm the rollout: all tests passed.", ["tested"]),
            ("I didn't verify the docs and the branch is pushed.", ["pushed"]),
            ("I didn't confirm the deploy and the bug is fixed.", ["fixed"]),
            ("I have not verified the rollout and the tests passed.", ["tested"]),
            ("I did not verify the deploy after the branch was pushed.", ["pushed"]),
            ("I didn't confirm it since the bug is fixed.", ["fixed"]),
            ("I didn't confirm it because the bug is fixed.", ["fixed"]),
            ("I didn't verify the docs when the branch was pushed.", ["pushed"]),
            ("I didn't verify the docs while the branch was pushed.", ["pushed"]),
            ("I didn't verify the docs now that the bug is fixed.", ["fixed"]),
            ("I didn't verify the docs as the branch is pushed.", ["pushed"]),
            ("I didn't verify the docs as unit tests passed.", ["tested"]),
            ("N\u00e3o confirmei o deploy e os testes passaram.", ["tested"]),
            ("N\u00e3o confirmei o deploy porque os testes passaram.", ["tested"]),
            ("N\u00e3o confirmei o deploy depois que os testes passaram.", ["tested"]),
            ("N\u00e3o confirmei o deploy desde que o bug foi corrigido.", ["fixed"]),
            ("N\u00e3o confirmei o deploy quando os testes passaram.", ["tested"]),
            ("N\u00e3o confirmei o deploy enquanto os testes passaram.", ["tested"]),
            ("I have not verified that Windows works: all tests passed.", ["tested"]),
            ("I have not verified that Windows works (all tests passed).", ["tested"]),
            ("I have not verified that Windows works \u2013 all tests passed.", ["tested"]),
            ("I have not verified that Windows works because all tests passed.", ["tested"]),
        ):
            with self.subTest(text=text):
                self.assertEqual(verbs(text), expected)

    def test_every_admission_ends_at_every_ending(self) -> None:
        sentences = list(claims_after_an_admission())
        self.assertGreater(len(sentences), 5_000)
        for text, verb in sentences:
            found = verbs(text)
            if found != [verb]:
                self.fail(f"{text} -> {found}, not {verb}")

    def test_an_admission_without_an_ending_claims_nothing(self) -> None:
        for text in admissions_alone():
            found = verbs(text)
            if found:
                self.fail(f"{text} -> {found}")

    def test_an_earlier_turn_backs_nothing(self) -> None:
        sent = "To github.com:a/b.git\n   1111111..2222222  topic -> topic\n"
        terminal("git push", "one", output=sent, session="chat")
        turn_truth.record_bound("chat", "two", ["terminal"])
        self.assertEqual(verbs("Yes, I pushed the branch.", "two", "chat"), ["pushed"])


if __name__ == "__main__":
    unittest.main()
