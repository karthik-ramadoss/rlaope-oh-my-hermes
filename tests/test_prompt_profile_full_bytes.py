"""`prompt_profile: full` sends what OMH sent before the setting existed, byte for byte.

The fixture's digests were taken from the tree without the setting; see `_prompt_surface_harness`.
"""
from __future__ import annotations

import unittest

from _prompt_surface_harness import FULL_MODEL, LEAN_MODEL, capture, digests, expected, setting_lines

# Every switch at its `full` value, under a lean profile: each piece comes back with its old wording of its own.
FULL_SPELLINGS = (
    ("unset", "", FULL_MODEL),
    ("unset, Opus 5.6", "", LEAN_MODEL),
    ("unset, no model", "", ""),
    ("full, Opus 5.6", setting_lines(prompt_profile="full"), LEAN_MODEL),
    ("auto, another model", setting_lines(prompt_profile="auto"), FULL_MODEL),
    ("auto, no model", setting_lines(prompt_profile="auto"), ""),
    ("unknown value", setting_lines(prompt_profile="leen", round_end="sometimes"), LEAN_MODEL),
    ("full, every switch written", setting_lines(
        prompt_profile="full", round_end="full", route_skill_line="full", recall_size="full", work_nudges="on",
        method_notes="true", calibration="yes", output_compactor="on"), LEAN_MODEL),
)


class FullProfileBytesTests(unittest.TestCase):
    def test_every_full_spelling_sends_the_same_bytes_as_before(self) -> None:
        for name, settings, model in FULL_SPELLINGS:
            with self.subTest(name):
                want, got = expected(model), digests(capture(settings, model))
                self.assertEqual(set(got), set(want))
                self.assertEqual([key for key in want if got[key] != want[key]], [])

    def test_the_fixture_covers_what_a_model_can_be_sent(self) -> None:
        rows = expected(FULL_MODEL)
        self.assertEqual({key.split("/")[0] for key in rows},
                         {"cli", "tui", "desktop", "omher", "slack", "discord", "telegram", "cron", "subagent"})
        spoken = {key.split("/", 1)[1] for key, (_digest, length) in rows.items() if length}
        silent = {key.split("/", 1)[1] for key in rows} - spoken
        # A turn that edited nothing is the only scenario that is quiet on every surface.
        self.assertEqual(silent, {"stop/no-edit"})


if __name__ == "__main__":
    unittest.main()
