"""`round_end: facts`: a turn is continued for something found wrong, and for an open plan only in a long-running mode."""
from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from unittest import mock

import _prompt_surface_harness as harness
from _prompt_surface_harness import LEAN_MODEL, SURFACES, capture, setting_lines

from _module_patch import patch_modules
from _delegation_state import PARENT, homes as delegation_homes
from omh.plugin_bundle.omh import base_prompt, claim_guard, dag_run
from omh.plugin_bundle.omh.dag_open_run_nudge import has_open_run
from omh.plugin_bundle.omh.hooks import verify_hooks
from test_dag_open_run_nudge import stored
from test_dag_tool import hermes_process, node, slots_table

AUTO = setting_lines(prompt_profile="auto")
BY_NAME = {surface.name: surface for surface in SURFACES}
TUI = BY_NAME["tui"]
CONSOLES = ("cli", "tui", "desktop", "omher")
CHATS = ("slack", "discord", "telegram", "cron")


class LeanRoundEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.rows = capture(AUTO, LEAN_MODEL, only=("stop/",))

    def test_nothing_found_ends_the_turn_on_every_surface(self) -> None:
        for surface in SURFACES:
            for kind in ("quiet", "undecidable", "ui", "dependency", "ci", "feature", "plan", "no-edit"):
                self.assertEqual(self.rows[f"{surface.name}/stop/{kind}"], "", f"{surface.name} {kind}")

    def test_a_stale_copy_is_named_with_its_place(self) -> None:
        for name in CONSOLES:
            text = self.rows[f"{name}/stop/copy"]
            self.assertIn("src/app/receipt.py", text)
            self.assertTrue(text.endswith(base_prompt.STOP_CLOSING.format(sentinel=verify_hooks.ROUND_END_SENTINEL)))
            self.assertNotIn("round-end consistency check", text)

    def test_a_broken_export_or_caller_continues_the_turn_everywhere(self) -> None:
        for surface in SURFACES:
            self.assertIn("`total`, which this module no longer defines", self.rows[f"{surface.name}/stop/export"])
            caller = self.rows[f"{surface.name}/stop/caller"]
            self.assertIn("src/app/use.py:5", caller)
            self.assertNotIn("OMH copy check", caller, "the caller note already names the place")
            self.assertTrue(caller.endswith(base_prompt.STOP_CLOSING_UNSTASHED))

    def test_a_failed_test_continues_the_turn(self) -> None:
        for name in CONSOLES + CHATS:
            self.assertIn(base_prompt.STOP_TESTS_FAILED, self.rows[f"{name}/stop/tests-failed"])

    def test_a_failure_seen_before_the_edit_does_not(self) -> None:
        failed = {"output": "FAILED tests/test_a.py::test_x - assert 1 == 2\n1 failed in 0.1s", "exit_code": 1}
        with harness.homes(AUTO, TUI) as made:
            harness.reset()
            harness.write(made, "src/app/invoice.py", harness.INVOICE)
            harness.turn(made, TUI, LEAN_MODEL, "old-failure", "tidy invoice.py")
            harness.tool_result(made, "old-failure", "terminal", {"command": "pytest -q"}, failed, "before")
            changed = harness.edit(made, "old-failure", "src/app/invoice.py", "sum(to_cents(row)", "sum( to_cents(row)")
            harness.tool_result(made, "old-failure", "terminal", {"command": "pytest -q"}, failed, "after")
            self.assertEqual(harness.stop(made, TUI, LEAN_MODEL, "old-failure", changed), "")

    def after_edit(self, before: list[dict[str, object]], after: dict[str, object]) -> str:
        with harness.homes(AUTO, TUI) as made:
            harness.reset()
            harness.write(made, "src/app/invoice.py", harness.INVOICE)
            harness.turn(made, TUI, LEAN_MODEL, "runs", "tidy invoice.py")
            for index, run in enumerate(before):
                harness.tool_result(made, "runs", "terminal", {"command": run["command"]}, run, f"before-{index}")
            changed = harness.edit(made, "runs", "src/app/invoice.py", "sum(to_cents(row)", "sum( to_cents(row)")
            harness.tool_result(made, "runs", "terminal", {"command": after["command"]}, after, "after")
            return harness.stop(made, TUI, LEAN_MODEL, "runs", changed)

    def test_only_a_failure_the_edit_added_continues_the_turn(self) -> None:
        def run(*names: str, command: str = "pytest -q", message: str = "assert 1 == 2") -> dict[str, object]:
            lines = "".join(f"FAILED tests/test_a.py::{name} - {message}\n" for name in names)
            return {"command": command, "output": f"{lines}{len(names)} failed in 0.1s", "exit_code": 1}

        self.assertEqual(self.after_edit([run("a", "b", "c")], run("a", "b")), "", "the edit fixed one")
        self.assertEqual(self.after_edit([run("a")], run("a", message="assert 3 == 2")), "", "the same test in new words")
        self.assertEqual(self.after_edit([run("a", "b")], run("a", command="pytest -q tests/test_a.py")), "", "another command")
        self.assertIn(base_prompt.STOP_TESTS_FAILED, self.after_edit([run("a")], run("a", "b")))
        self.assertIn(base_prompt.STOP_TESTS_FAILED, self.after_edit([], run("a")))
        unnamed = {"command": "npm test", "output": "1 failed", "exit_code": 1}
        self.assertEqual(self.after_edit([unnamed], unnamed), "", "nothing to compare")
        self.assertIn(base_prompt.STOP_TESTS_FAILED, self.after_edit([], unnamed))

    def test_the_sentinel_still_returns_the_answer_as_it_was(self) -> None:
        with harness.homes(AUTO, TUI) as made:
            harness.reset()
            harness.write(made, "src/app/invoice.py", harness.INVOICE)
            harness.turn(made, TUI, LEAN_MODEL, "stash", "change the rounding")
            harness.write(made, "src/app/receipt.py", harness.RECEIPT)
            changed = harness.edit(made, "stash", "src/app/invoice.py", "round(scaled)", "round(scaled + 0.5)")
            self.assertIn(verify_hooks.ROUND_END_SENTINEL,
                          harness.stop(made, TUI, LEAN_MODEL, "stash", changed, answer="Rounding changed."))
            self.assertEqual(verify_hooks.restore_round_end_answer(
                session_id="stash", response_text=verify_hooks.ROUND_END_SENTINEL), "Rounding changed.")

    def test_the_claim_guard_still_speaks(self) -> None:
        with harness.homes(AUTO, TUI) as made, \
                mock.patch.object(claim_guard, "pre_verify_nudge", return_value="[OMH receipt notice] claim"):
            harness.reset()
            self.assertEqual(harness.stop(made, TUI, LEAN_MODEL, "claims"), "[OMH receipt notice] claim")


class StalePlaceTests(unittest.TestCase):
    """What cannot be decided is passed over; what can be found beside it is still found."""

    def stop(self, files: dict[str, str], edits: tuple[tuple[str, str, str], ...], *also: str) -> str:
        with harness.homes(AUTO, TUI) as made:
            harness.reset()
            harness.write(made, "pyproject.toml", "[project]\nname='app'\n")
            for path, text in {"src/app/__init__.py": "", "src/app/invoice.py": harness.INVOICE, **files}.items():
                harness.write(made, path, text)
            harness.turn(made, TUI, LEAN_MODEL, "places", "change the rounding in invoice.py")
            changed = [harness.edit(made, "places", *each) for each in edits]
            return harness.stop(made, TUI, LEAN_MODEL, "places", *changed, *also)

    ROUNDING = ("src/app/invoice.py", "round(scaled)", "round(scaled + 0.5)")

    def test_an_undecidable_file_beside_the_edit_does_not_hide_a_copy(self) -> None:
        copy = {"src/app/receipt.py": harness.RECEIPT}
        broken = "def half(:\n    return 1\n"
        for name, text in (
            ("typescript", self.stop({**copy, "web/a.ts": "export const a = 1\n"}, (self.ROUNDING, ("web/a.ts", "= 1", "= 2")))),
            ("a file with no snapshot", self.stop(copy, (self.ROUNDING,), "web/style.css")),
            ("an edited file that does not parse",
             self.stop({**copy, "src/app/aaa.py": broken}, (self.ROUNDING, ("src/app/aaa.py", "return 1", "return 2")))),
            ("an unreadable file", self.stop({**copy, "src/app/aaa.py": "x = 1\n" * 90000}, (self.ROUNDING,))),
            ("a change outside every definition",
             self.stop({**copy, "src/app/aaa.py": "print('one')\n"}, (self.ROUNDING, ("src/app/aaa.py", "one", "two")))),
        ):
            self.assertIn("to_cents in src/app/receipt.py", text, name)

    def test_a_link_out_of_the_workspace_is_passed_over(self) -> None:
        with harness.homes(AUTO, TUI) as made, tempfile.TemporaryDirectory() as outside:
            harness.reset()
            for path, text in {"src/app/invoice.py": harness.INVOICE, "src/app/receipt.py": harness.RECEIPT}.items():
                harness.write(made, path, text)
            try:
                os.symlink(outside, made.workspace / "src" / "app" / "aaa", target_is_directory=True)
            except OSError:
                self.skipTest("this host makes no symlinks")
            harness.turn(made, TUI, LEAN_MODEL, "link", "change the rounding")
            changed = harness.edit(made, "link", *self.ROUNDING)
            self.assertIn("to_cents in src/app/receipt.py", harness.stop(made, TUI, LEAN_MODEL, "link", changed))

    def test_up_to_three_places_are_named(self) -> None:
        copies = {f"src/app/copy_{index}.py": harness.RECEIPT for index in range(5)}
        text = self.stop(copies, (self.ROUNDING,))
        self.assertEqual([line for line in text.split("\n") if " in src/app/copy_" in line],
                         [f"to_cents in src/app/copy_{index}.py" for index in range(3)])

    def test_a_place_another_note_names_is_left_out_by_its_whole_path(self) -> None:
        caller = "from app.invoice import total\n\n\ndef x():\n    return total([1])\n"
        text = self.stop({"src/app/use.py": caller, "app/use.py": harness.RECEIPT, "use.py": harness.RECEIPT},
                         (("src/app/invoice.py", "def total(rows):", "def total(rows, n):"), self.ROUNDING))
        self.assertIn("src/app/use.py:5", text)
        self.assertNotIn("in src/app/use.py", text.partition("OMH copy check")[2])
        self.assertIn("to_cents in app/use.py", text)
        self.assertIn("to_cents in use.py", text)

    def test_nothing_found_says_nothing(self) -> None:
        self.assertEqual(self.stop({"web/a.ts": "export const a = 1\n"}, (self.ROUNDING, ("web/a.ts", "= 1", "= 2"))), "")


class LongRunningPlanTests(unittest.TestCase):
    def stop_with_plan(self, prepare=lambda made: None, **extra: object) -> str:
        with harness.homes(AUTO, TUI) as made:
            harness.reset()
            harness._plan(made, "plan", **extra)
            prepare(made)
            return harness.stop(made, TUI, LEAN_MODEL, "plan", "notes.md")

    def test_an_open_plan_alone_does_not_continue_the_turn(self) -> None:
        self.assertEqual(self.stop_with_plan(), "")
        # A planning workflow ends with its plan: it is not a run that carries one out.
        self.assertEqual(self.stop_with_plan(lambda made: harness._workflow(made, "plan", "plan")), "")
        self.assertEqual(self.stop_with_plan(lambda made: harness._workflow(made, "another-session", "ultrawork")), "")

    def test_an_orchestrating_workflow_does(self) -> None:
        for workflow in ("ultrawork", "ralph", "loop"):
            text = self.stop_with_plan(lambda made, name=workflow: harness._workflow(made, "plan", name))
            self.assertEqual(text, "[OMH plan todo] 2 items are open and none is blocked: run the suite.")

    def test_a_plan_the_user_paused_does_not(self) -> None:
        self.assertEqual(self.stop_with_plan(lambda made: harness._workflow(made, "plan", "ultrawork"),
                                             deferred_reason="the user asked for something else"), "")

    def test_a_persistent_worker_or_an_open_dag_run_does(self) -> None:
        for target, value in (("persistent_claim.current", object()), ("has_open_run", True)):
            with mock.patch.object(verify_hooks.persistent_claim if "." in target else verify_hooks,
                                   target.rpartition(".")[2], return_value=value):
                self.assertIn("2 items are open", self.stop_with_plan(), target)
        with mock.patch.object(verify_hooks.persistent_claim, "current", side_effect=ValueError("Worker board mismatch")):
            self.assertIn("2 items are open", self.stop_with_plan())

    def test_a_dag_run_is_open_until_it_is_finished_or_paused(self) -> None:
        now = time.time()
        with delegation_homes() as home, patch_modules(hermes_process(1000)):
            slots_table(home)
            found = {"session_id": PARENT, "omh_home": str(home.omh), "hermes_home": str(home.hermes)}
            self.assertFalse(has_open_run(**found))
            record = stored(home, [node("a")], now)
            self.assertTrue(has_open_run(**found))
            self.assertFalse(has_open_run(**{**found, "session_id": "someone-else"}))
            path = dag_run.record_path(home.omh, PARENT, "feat")
            for closed in ("paused_at", "cancelled_at"):
                dag_run.write_run(path, {**record, closed: now})
                self.assertFalse(has_open_run(**found), closed)


class LeanShellRoundEndTests(unittest.TestCase):
    """Hermes calls no `pre_verify` for a shell-only edit: the same facts ride the command's result."""

    def note(self, settings: str, new: str) -> str:
        from test_shell_round_end import PRICING  # its fixture, read through this module's homes

        with harness.homes(settings, TUI) as made:
            harness.reset()
            harness.write(made, "pyproject.toml", "[project]\nname='app'\n")
            harness.write(made, "pricing.py", PRICING)
            harness.write(made, "use.py", "from pricing import compute_fee\n\n\ndef one():\n    return compute_fee(1, 2)\n")
            harness.turn(made, TUI, LEAN_MODEL, "shell", "add a minimum fee to compute_fee")
            args = {"command": "sed -i s/a/b/ pricing.py"}
            verify_hooks.note_tool_batch("shell", [{"id": "c1"}])
            harness.consistency_trigger.snapshot_before_edit(
                {"tool_name": "terminal", "session_id": "shell", "turn_id": "t1", "tool_call_id": "c1"}, args)
            harness.write(made, "pricing.py", PRICING.replace("amount_cents: int, rate_bp: int", new))
            return harness.tool_result(made, "shell", "terminal", args, {"output": "", "exit_code": 0}, "c1")

    def test_a_broken_call_is_named_and_the_advice_is_not(self) -> None:
        broken = "amount_cents: int, rate_bp: int, minimum: int"
        full, lean = self.note("", broken), self.note(AUTO, broken)
        self.assertIn("use.py:5", json.loads(lean)["omh_round_end"])
        self.assertIn("Map each requirement", full)
        self.assertNotIn("Map each requirement", lean)
        quiet = self.note(AUTO, "amount_cents: int, rate_bp: int, minimum: int = 0")
        self.assertNotIn("omh_", quiet)


if __name__ == "__main__":
    unittest.main()
