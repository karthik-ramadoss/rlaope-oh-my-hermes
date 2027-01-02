"""`prompt_profile` and its switches: what each value decides, per piece, surface and model."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _prompt_surface_harness as harness
from _prompt_surface_harness import FULL_MODEL, LEAN_MODEL, SURFACES, capture, setting_lines

from omh.plugin_bundle.omh import base_prompt, prompt_profile
from omh.plugin_bundle.omh.console_choices import CONSOLE_CHOICES_LINE, TIMED_OUT_LINE, VISUALS_LINE
from omh.plugin_bundle.omh.defect_fix_method import METHOD_BLOCK
from omh.plugin_bundle.omh.hooks import llm_hooks
from omh.plugin_bundle.omh.omher_surface import MEDIA_LINE
from omh.plugin_bundle.omh.prompt_profile import FULL, lean_model, prompt_settings

LEAN = setting_lines(prompt_profile="lean")
AUTO = setting_lines(prompt_profile="auto")
BY_NAME = {surface.name: surface for surface in SURFACES}
TUI, SLACK, OMHER, CRON, CHILD = (BY_NAME[name] for name in ("tui", "slack", "omher", "cron", "subagent"))


class SettingTests(unittest.TestCase):
    def setUp(self) -> None:
        prompt_profile.reset_prompt_profile_state()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)

    def write(self, body: str) -> None:
        (self.home / "config.yaml").write_text(
            f"plugins:\n  entries:\n    omh:\n      settings:\n{body}", encoding="utf-8")

    def test_only_opus_5_6_is_a_lean_model(self) -> None:
        for model in ("claude-opus-5-6", "anthropic/claude-opus-5.6", "global.anthropic.claude-opus-5-6",
                      "openrouter/anthropic/claude-opus-5.6", "Anthropic/Claude-Opus-5.6", "claude-opus-5-6[1m]",
                      "claude-opus-5-6-20261014", "claude-opus-5-6-2026-10-14", "claude-opus-5-6@20261014",
                      "claude-opus-5-6-20261014[1m]", "anthropic.claude-opus-5-6", "us.anthropic.claude-opus-5-6-v1:0",
                      "apac.anthropic.claude-opus-5-6-20261014-v1:0", "bedrock/eu.anthropic.claude-opus-5-6-v1",
                      "us.anthropic.claude-opus-5-6-20261014-v1:0[1m]"):
            self.assertTrue(lean_model(model), model)
        for model in ("", None, 5, "opus", "claude-opus-5-5", "claude-sonnet-5-6", "claude-opus-5-6-fast", "gpt-5.6-sol",
                      "claude-opus-5-60", "my-claude-opus-5-6", "a-model-nobody-listed",
                      "claude-opus-5-6:thinking", "claude-opus-5-5-20261014", "us.anthropic.claude-sonnet-5-6-v1:0",
                      "claude-opus-5-6-2026", "claude-opus-5-6[2m]", "claude-opus-5-20260601", "us.other.claude-opus-5-6",
                      "claude-opus-5-6-fast-v1:0"):
            self.assertFalse(lean_model(model), model)

    def test_no_file_no_setting_and_an_unreadable_file_are_full(self) -> None:
        self.assertEqual(prompt_settings(self.home, LEAN_MODEL), FULL)
        self.write("        recall_mode: auto\n")
        self.assertEqual(prompt_settings(self.home, LEAN_MODEL), FULL)
        (self.home / "config.yaml").write_bytes(b"\xff\xfe prompt_profile: lean")
        self.assertEqual(prompt_settings(self.home, LEAN_MODEL), FULL)
        self.write("\tprompt_profile: lean\n")
        self.assertEqual(prompt_settings(self.home, LEAN_MODEL), FULL)

    def test_an_unknown_value_is_full_and_logged_once(self) -> None:
        self.write("        prompt_profile: leen\n")
        with self.assertLogs("omh.prompt_profile", "WARNING") as logs:
            self.assertEqual(prompt_settings(self.home, LEAN_MODEL), FULL)
            self.write("        prompt_profile: leen\n        recall_mode: auto\n")
            self.assertEqual(prompt_settings(self.home, LEAN_MODEL), FULL)
        self.assertEqual(len(logs.output), 1)

    def test_a_change_applies_on_the_next_read(self) -> None:
        self.write("        prompt_profile: lean\n")
        self.assertTrue(prompt_settings(self.home, FULL_MODEL).lean)
        self.write("        prompt_profile: full\n")
        self.assertFalse(prompt_settings(self.home, FULL_MODEL).lean)
        self.write("        prompt_profile: auto\n")
        self.assertTrue(prompt_settings(self.home, LEAN_MODEL).lean)
        self.assertFalse(prompt_settings(self.home, FULL_MODEL).lean)

    def test_a_file_is_kept_only_once_its_last_write_is_well_past(self) -> None:
        # Windows can give two quick writes one timestamp, and `lean` and `full` are the same length.
        self.write("        prompt_profile: lean\n")
        prompt_settings(self.home, FULL_MODEL)
        self.assertFalse(prompt_profile._read)
        later = prompt_profile.time.time_ns() + 2 * prompt_profile._SETTLED_NS
        with mock.patch.object(prompt_profile.time, "time_ns", return_value=later):
            prompt_settings(self.home, FULL_MODEL)
            self.assertTrue(prompt_profile._read)
            with mock.patch.object(prompt_profile, "_parse", side_effect=AssertionError("read again")):
                self.assertTrue(prompt_settings(self.home, FULL_MODEL).lean)

    def test_each_switch_wins_over_the_profile_in_both_directions(self) -> None:
        for name, values in prompt_profile.SWITCHES.items():
            full, lean = values[0], values[1]
            for profile, base, written in (("full", full, lean), ("lean", lean, full)):
                self.write(f"        prompt_profile: {profile}\n")
                before = prompt_settings(self.home, LEAN_MODEL)
                self.assertEqual(getattr(before, name), {"on": True, "off": False}.get(base, base))
                self.write(f"        prompt_profile: {profile}\n        {name}: {written}\n")
                after = prompt_settings(self.home, LEAN_MODEL)
                self.assertEqual(getattr(after, name), {"on": True, "off": False}.get(written, written))
                self.assertEqual(after._replace(**{name: getattr(before, name)}), before, f"{name} moved another piece")

    def test_the_model_note_is_bounded(self) -> None:
        for index in range(prompt_profile._MAX_SESSIONS + 5):
            prompt_profile.note_session_model(f"s{index}", LEAN_MODEL)
        self.assertEqual(len(prompt_profile._models), prompt_profile._MAX_SESSIONS)
        self.assertNotIn("s0", prompt_profile._models)


class LeanSessionTests(unittest.TestCase):
    def test_the_section_says_the_same_on_every_surface(self) -> None:
        rows = capture(AUTO, LEAN_MODEL, only=("section/",))
        for surface in SURFACES:
            text = rows[f"{surface.name}/section/session"]
            self.assertTrue(text.startswith(f"<awareness>\n{base_prompt.SESSION_BODY}"), surface.name)
            self.assertNotIn("<main>", text)
            session = text.partition("\n<delegation>\n")[0].removeprefix("<awareness>\n")
            self.assertEqual(session.rstrip("\n"), base_prompt.SESSION_BODY)
            self.assertLessEqual(len(session), 1500, surface.name)
        self.assertTrue(rows["subagent/section/session"].endswith(f"<delegation>\n{base_prompt.CHILD_BODY}"))
        self.assertLessEqual(len(base_prompt.CHILD_BODY), 500)
        self.assertNotIn("Surface: ", "".join(rows.values()))

    def test_the_frozen_text_names_no_model_and_keeps_the_promises_every_profile_makes(self) -> None:
        for name in ("opus", "claude", "gpt", "sonnet"):
            self.assertNotIn(name, base_prompt.SESSION_BODY.lower() + base_prompt.CHILD_BODY.lower())
        for words in ("spending money", "deleting the user's data", "sharing data", "merging", "credentials", "Secret values",
                      "mid-turn gets one line before the next tool call", "A request is that yes only when it already gives the target",
                      "A deletion or move needs the exact paths, a payment the payee and total"):
            self.assertIn(words, base_prompt.SESSION_BODY)
        self.assertIn(base_prompt.APPROVAL, base_prompt.SESSION_BODY)

    def test_a_session_without_the_section_gets_the_lean_text_on_its_message_once(self) -> None:
        with harness.homes(LEAN, TUI) as made:
            harness.reset()
            first = harness.turn(made, TUI, LEAN_MODEL, "no-section", "hi", first=True, section=False)
            self.assertIn(base_prompt.SESSION_BODY, first)
            self.assertNotIn("[OMH Awareness]", first)
            history = [{"role": "user", "content": "hi", "api_content": f"hi\n\n{first}"},
                       {"role": "user", "content": harness.REQUESTS["review"]}]
            again = harness.turn(made, TUI, LEAN_MODEL, "no-section", harness.REQUESTS["review"], history=history, section=False)
            self.assertNotIn(base_prompt.SESSION_BODY, again)


class ModelSwitchTests(unittest.TestCase):
    """`auto`, one session, two models: the frozen section stays, the turn text follows the model."""

    def run_switch(self, first: str, second: str) -> tuple[str, str, str]:
        with harness.homes(AUTO, TUI) as made:
            harness.reset()
            section = harness.sections(TUI, first, "switched")
            llm_hooks._awareness_section_carries_primer("switched", is_first_turn=True)
            before = harness.turn(made, TUI, first, "switched", harness.REQUESTS["defect"], section=False)
            stopped = harness.turn(made, TUI, second, "switched", "go on, " + harness.REQUESTS["defect"], section=False)
            return section, before, stopped

    def test_from_opus_5_6_to_another_model(self) -> None:
        section, before, after = self.run_switch(LEAN_MODEL, FULL_MODEL)
        self.assertIn(base_prompt.SESSION_BODY, section)
        self.assertNotIn(METHOD_BLOCK, before)
        self.assertIn(METHOD_BLOCK, after)
        self.assertNotIn("[OMH Awareness]", after, "the session already has an OMH section")

    def test_from_another_model_to_opus_5_6(self) -> None:
        section, before, after = self.run_switch(FULL_MODEL, LEAN_MODEL)
        self.assertIn("[OMH Awareness]", section)
        self.assertIn(METHOD_BLOCK, before)
        self.assertNotIn(METHOD_BLOCK, after)
        self.assertNotIn(base_prompt.SESSION_BODY, after)
        self.assertEqual(after.count(base_prompt.APPROVAL), 1, "the frozen full text has no Approval paragraph")

    def test_the_approval_paragraph_is_sent_once_and_again_when_a_compaction_dropped_it(self) -> None:
        with harness.homes(AUTO, TUI) as made:
            harness.reset()
            harness.sections(TUI, FULL_MODEL, "late")
            llm_hooks._awareness_section_carries_primer("late", is_first_turn=True)
            self.assertNotIn(base_prompt.APPROVAL, harness.turn(made, TUI, FULL_MODEL, "late", "hi", section=False))
            first = harness.turn(made, TUI, LEAN_MODEL, "late", "hi", section=False)
            self.assertIn(base_prompt.APPROVAL, first)
            told = [{"role": "user", "content": "hi", "api_content": f"hi\n\n{first}"}, {"role": "user", "content": "go on"}]
            self.assertEqual(harness.turn(made, TUI, LEAN_MODEL, "late", "go on", section=False, history=told), "")
            # A person quoting the paragraph has not been told it by OMH.
            quoted = [{"role": "user", "content": base_prompt.APPROVAL}, {"role": "user", "content": "go on"}]
            for history in (quoted, None):
                self.assertIn(base_prompt.APPROVAL, harness.turn(made, TUI, LEAN_MODEL, "late", "go on", section=False, history=history))

    def test_a_resumed_session_hears_it_once_too(self) -> None:
        with harness.homes(AUTO, TUI) as made:
            harness.reset()
            self.assertIn(base_prompt.APPROVAL, harness.turn(made, TUI, LEAN_MODEL, "resumed", "hi again", section=False))
            whole = harness.turn(made, TUI, LEAN_MODEL, "resumed-2", "hi", first=True, section=False)
            self.assertEqual(whole.count(base_prompt.APPROVAL), 1)

    def test_tool_results_follow_the_turns_model(self) -> None:
        with harness.homes(AUTO, TUI) as made:
            for model, nudged in ((LEAN_MODEL, False), (FULL_MODEL, True)):
                harness.reset()
                text = harness._edits(made, TUI, model, f"tools-{nudged}")
                self.assertEqual("omh_" in text, nudged, text)

    def test_a_fork_with_the_parents_id_does_not_change_the_sessions_model(self) -> None:
        with harness.homes(AUTO, TUI) as made:
            harness.turn(made, TUI, LEAN_MODEL, "parent", "hello")
            harness.turn(made, TUI, FULL_MODEL, "parent", "hello", section=False, parent_session_id="parent")
            self.assertTrue(prompt_profile.session_prompt_settings(made.hermes, "parent").lean)

    def test_a_workflow_line_is_not_repeated_or_lost_across_a_switch(self) -> None:
        with harness.homes(AUTO, TUI) as made:
            harness.reset()
            harness._workflow(made, "flow")
            first = harness.turn(made, TUI, LEAN_MODEL, "flow", "continue")
            self.assertIn("[OMH Active Workflow] plan is active.", first)
            history = [{"role": "user", "content": "continue", "api_content": f"continue\n\n{first}"},
                       {"role": "user", "content": "next"}]
            self.assertEqual(harness.turn(made, TUI, LEAN_MODEL, "flow", "next", history=history), "")
            (made.omh / "state" / "plan-state.json").unlink()
            for model, words in ((LEAN_MODEL, base_prompt.TURN_WORKFLOW_ENDED), (FULL_MODEL, llm_hooks.ACTIVE_WORKFLOW_ENDED_LINE)):
                ended = harness.turn(made, TUI, model, "flow", "next", history=history)
                self.assertIn(words, ended)
                told = [{"role": "user", "content": "next", "api_content": f"next\n\n{ended}"}, {"role": "user", "content": "more"}]
                for reader in (LEAN_MODEL, FULL_MODEL):
                    self.assertNotIn("[OMH Active Workflow]", harness.turn(made, TUI, reader, "flow", "more", history=told))


def bare(text: str) -> str:
    """A lean turn's context without the fence and the surface line: what this turn in particular was told."""
    lines = text.removeprefix(f"{llm_hooks.OMH_CONTEXT_FENCE_OPEN}\n{llm_hooks.OMH_CONTEXT_FENCE_NOTE}\n")
    lines = lines.removesuffix(llm_hooks.OMH_CONTEXT_FENCE_CLOSE)
    return "\n".join(line for line in lines.split("\n") if line and not line.startswith("Surface: ") and line != MEDIA_LINE)


class SurfaceLineTests(unittest.TestCase):
    def test_each_surface_says_what_it_is_on_its_turn(self) -> None:
        wanted = {"cli": "Surface: terminal.", "tui": "omh_ui draws panels", "desktop": "Surface: Hermes Desktop.",
                  "omher": "Surface: omher app.", "slack": "several people", "discord": "several people",
                  "telegram": "Surface: telegram chat.", "cron": base_prompt.SURFACE_UNATTENDED, "subagent": ""}
        rows = capture(AUTO, LEAN_MODEL, only=("first/question",))
        for surface in SURFACES:
            text = rows[f"{surface.name}/first/question"]
            self.assertIn(wanted[surface.name], text)
            self.assertEqual(text.count("Surface: "), 0 if surface is CHILD else 1)
            self.assertEqual(text.count(MEDIA_LINE), 1 if surface is OMHER else 0)

    def test_it_is_said_again_only_when_it_changes_or_was_dropped(self) -> None:
        with harness.homes(LEAN, TUI) as made:
            harness.reset()
            history: list[dict[str, str]] = []

            def turn(surface: harness.Surface) -> str:
                text = harness.turn(made, surface, LEAN_MODEL, "moved", "hi", history=[*history, {"role": "user", "content": "hi"}])
                history.append({"role": "user", "content": "hi", "api_content": f"hi\n\n{text}"})
                return text

            self.assertIn("Surface: OMH terminal.", turn(TUI))
            self.assertEqual(turn(TUI), "")
            self.assertIn("Surface: Slack.", turn(SLACK))
            self.assertEqual(turn(SLACK), "")
            self.assertIn("Surface: OMH terminal.", turn(TUI))
            history.clear()
            self.assertIn("Surface: OMH terminal.", turn(TUI))

    def test_a_full_turn_has_none(self) -> None:
        rows = capture("", LEAN_MODEL, only=("first/", "state/"))
        self.assertNotIn("Surface: ", "".join(rows.values()))


class LeanTurnTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.rows = capture(AUTO, LEAN_MODEL, only=("first/", "later/", "no-skill-view/", "state/", "tool/"))

    def test_an_ordinary_turn_gets_nothing_but_its_surface(self) -> None:
        for surface in SURFACES:
            for kind in ("question", "work", "candidates", "defect"):
                for when in ("first", "later", "no-skill-view"):
                    self.assertEqual(bare(self.rows[f"{surface.name}/{when}/{kind}"]), "", f"{surface.name} {when} {kind}")

    def test_every_surface_gets_the_consent_text_of_a_decided_gate(self) -> None:
        gates = {"spend": "spend-gate", "delete": "workspace-file-operator", "send": "connector-operator",
                 "share": "data-share-review", "secret": "provider-profile-posture"}
        for surface in SURFACES:
            for kind, gate in gates.items():
                for when in ("first", "later", "no-skill-view"):
                    self.assertIn(base_prompt.TURN_GATES[gate], self.rows[f"{surface.name}/{when}/{kind}"],
                                  f"{surface.name} {when} {kind}")

    def test_the_decided_skill_is_named_once_and_only_where_it_can_be_loaded(self) -> None:
        for surface in SURFACES:
            self.assertIn('skill_view(name="', self.rows[f"{surface.name}/later/review"])
            self.assertEqual(bare(self.rows[f"{surface.name}/no-skill-view/review"]), "")
        self.assertNotIn("Skills that may fit", "".join(self.rows.values()))

    def test_how_to_text_is_gone_and_the_facts_stay(self) -> None:
        text = "".join(value for key, value in self.rows.items() if "/tool/" not in key)
        for gone in (METHOD_BLOCK, CONSOLE_CHOICES_LINE, TIMED_OUT_LINE, VISUALS_LINE, "[OMH Plan Follow-on]",
                     "[OMH continuation claim]"):
            self.assertNotIn(gone, text)
        self.assertIn(base_prompt.TURN_CHOICE_TIMED_OUT, self.rows["tui/state/clarify-timed-out"])
        self.assertIn(base_prompt.TURN_IMAGES, self.rows["tui/state/images"])
        self.assertIn("1/3 done. Active: run the suite. Open: open the pull request.", self.rows["slack/state/plan"])
        self.assertIn("paused by the user: the user asked for the release notes first.", self.rows["cron/state/deferred"])
        self.assertIn("accepted plan is kept in omh_todo", self.rows["desktop/state/held-write"])
        self.assertIn(base_prompt.TURN_RECOVERY["interrupted"], self.rows["tui/state/interrupted"])
        self.assertIn("Turn budget: 600 seconds.", self.rows["tui/state/budget"])
        self.assertIn("proc_1 exited with code 1", self.rows["slack/state/failed-wait"])
        self.assertIn("omh capability-policy enable", self.rows["tui/state/family-off"])

    def test_every_lean_turn_is_inside_the_fence_omh_desktop_reads(self) -> None:
        for key, text in self.rows.items():
            if text and "/tool/" not in key:
                self.assertTrue(text.startswith(f"{llm_hooks.OMH_CONTEXT_FENCE_OPEN}\n{llm_hooks.OMH_CONTEXT_FENCE_NOTE}\n"), key)

    def test_no_lean_row_is_longer_than_its_full_row(self) -> None:
        full = capture("", LEAN_MODEL, only=("section/", "first/", "later/", "no-skill-view/", "state/", "stop/", "recall/"))
        lean = capture(AUTO, LEAN_MODEL, only=("section/", "stop/", "recall/")) | self.rows
        # Apart from the surface line, which `full` never sends.
        extra = {surface.name: max((len(line) + 2 for line in lean[f"{surface.name}/first/question"].split("\n")
                                    if line.startswith("Surface: ")), default=0) for surface in SURFACES}
        longer = [key for key in full if (bare(lean[key]) or "Surface: " not in lean[key])
                  and len(lean[key]) - ("Surface: " in lean[key]) * extra[key.split("/", 1)[0]] > len(full[key])]
        # Sending from a session that cannot load skills got no consent step at all before.
        self.assertEqual({key.split("/", 1)[1] for key in longer}, {"no-skill-view/send"})


class SwitchTests(unittest.TestCase):
    """Each switch alone, on and off, against the profile it is written in."""

    def rows(self, only: str, surface: harness.Surface = TUI, **settings: str) -> str:
        found = capture(setting_lines(**settings), LEAN_MODEL, surfaces=(surface,), only=(only,))
        return "\n".join(found.values())

    def check(self, switch: str, full: str, lean: str, only: str, marker: str, surface: harness.Surface = TUI) -> None:
        for profile in ("full", "lean"):
            self.assertIn(marker, self.rows(only, surface, prompt_profile=profile, **{switch: full}), (switch, profile, full))
            self.assertNotIn(marker, self.rows(only, surface, prompt_profile=profile, **{switch: lean}), (switch, profile, lean))

    def test_method_notes(self) -> None:
        self.check("method_notes", "on", "off", "first/defect", METHOD_BLOCK)
        self.check("method_notes", "on", "off", "first/question", CONSOLE_CHOICES_LINE)
        self.check("method_notes", "on", "off", "tool/edits", "Map each requirement")

    def test_work_nudges(self) -> None:
        self.check("work_nudges", "on", "off", "state/plan-accepted", "[OMH Plan Follow-on]")
        self.check("work_nudges", "on", "off", "state/continuation-claim", "[OMH continuation claim]")
        self.check("work_nudges", "on", "off", "tool/searches", "omh_engagement")

    def test_calibration(self) -> None:
        self.check("calibration", "on", "off", "section/", "<main>")
        for section in ("<child>", "<category>"):
            self.check("calibration", "on", "off", "section/", section, CHILD)

    def test_output_compactor(self) -> None:
        self.check("output_compactor", "on", "off", "tool/large-output", "[OMH output compacted:")
        with harness.homes(setting_lines(output_compactor="on"), TUI) as made, mock.patch.dict(os.environ, {"OMH_COMPACT_OUTPUT": "0"}):
            self.assertNotIn("[OMH output compacted:", harness._large(made, TUI, LEAN_MODEL, "env-off"))

    def test_recall_size(self) -> None:
        self.check("recall_size", "full", "lean", "recall/generic", "<record ")

    def test_round_end(self) -> None:
        self.check("round_end", "full", "facts", "stop/ui", "OMH served-surface verification gate")
        self.check("round_end", "full", "facts", "stop/undecidable", "OMH round-end consistency check")

    def test_route_skill_line(self) -> None:
        lead = base_prompt.TURN_SKILL.partition("{")[0]
        for profile in ("full", "lean"):
            full, lean, off = (self.rows("later/review", prompt_profile=profile, route_skill_line=value, skill_suggestions="off")
                               for value in ("full", "lean", "off"))
            self.assertIn("Skills that may fit this request", full)
            self.assertIn(lead, lean)
            self.assertEqual(bare(off), "")
            # Turning the line off never turns the consent step off.
            for value in ("lean", "off"):
                self.assertIn(base_prompt.TURN_GATES["spend-gate"],
                              self.rows("later/spend", prompt_profile=profile, route_skill_line=value))

    def test_skill_suggestions_written_on_come_back_under_lean(self) -> None:
        self.assertEqual(bare(self.rows("later/candidates", prompt_profile="lean")), "")
        self.assertIn("Skills that may fit this request", self.rows("later/candidates", prompt_profile="lean", skill_suggestions="on"))
        self.assertIn("Skills that may fit this request", self.rows("later/candidates", route_skill_line="off"))

    def test_consent_text_survives_a_declined_or_uninstalled_or_disabled_skill(self) -> None:
        gate = base_prompt.TURN_GATES["spend-gate"]
        request = harness.REQUESTS["spend"]
        with harness.homes(LEAN, TUI) as made:
            harness.reset()
            declined = harness.turn(made, TUI, LEAN_MODEL, "declined", f"{request}. Do not load any skills.")
            self.assertNotIn("skill_view", declined)
            with mock.patch.object(llm_hooks, "hermes_loadable_skill_names", return_value=frozenset({"omh-routing"})):
                missing = harness.turn(made, TUI, LEAN_MODEL, "missing", request)
            self.assertNotIn("skill_view", missing)
            self.assertIn(gate, missing)
            with mock.patch.object(llm_hooks, "read_disabled_family_ids", return_value=(("operate_and_observe",), "")):
                self.assertIn(gate, harness.turn(made, TUI, LEAN_MODEL, "disabled", request))


if __name__ == "__main__":
    unittest.main()
