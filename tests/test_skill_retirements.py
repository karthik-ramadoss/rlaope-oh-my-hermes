"""The retirement table: one lookup, and the one-line pointer each place that resolves a skill name gives."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from unittest.mock import patch

from _cli_harness import run_cli
from _test_temp_root import temporary_root

from omh.install import installer
from omh.installer import install_skill_pack
from omh.manifest import read_manifest
from omh.paths import OmhPaths
from omh.plugin_bundle.omh import skill_retirements
from omh.plugin_bundle.omh.skill_retirements import SkillRetirement, retirement_pointer, skill_retirement
from omh.skills import catalog

ROWS = (
    SkillRetirement("old-skill", "omh-old-skill", "omh-code-review", "7.0.4"),
    SkillRetirement("gone-skill", "omh-gone-skill", "", "7.0.4"),
    SkillRetirement("older-skill", "omh-older-skill", "omh-old-skill", "7.0.3"),
    SkillRetirement("loop-a", "omh-loop-a", "omh-loop-b", "7.0.4"),
    SkillRetirement("loop-b", "omh-loop-b", "omh-loop-a", "7.0.4"),
)
MOVED = "`omh-old-skill` was retired in OMH 7.0.4; use `omh-code-review` instead."
GONE = "`omh-gone-skill` was retired in OMH 7.0.4; no skill replaces it, so ask for the task directly."


class ShippedTableTests(unittest.TestCase):
    def test_every_row_names_a_removed_skill_and_a_successor_that_exists(self) -> None:
        labels = {catalog.omh_skill_display_name(name) for name in catalog.installable_skill_names()}
        keys = [key for row in skill_retirements.RETIREMENTS for key in {row.name, row.label}]
        self.assertEqual(len(keys), len(set(keys)))
        for row in skill_retirements.RETIREMENTS:
            with self.subTest(row=row.label):
                self.assertNotIn(row.label, labels)
                self.assertNotIn(row.name, catalog.installable_skill_names())
                if row.successor:
                    self.assertIn(skill_retirement(row.label).successor, labels)

    def test_no_skill_is_retired_by_the_table_yet(self) -> None:
        self.assertEqual(skill_retirements.RETIREMENTS, ())
        self.assertEqual(retirement_pointer("code-review"), "")


class RetirementTests(unittest.TestCase):
    def setUp(self) -> None:
        patcher = patch.object(skill_retirements, "RETIREMENTS", ROWS)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_one_lookup_for_every_spelling(self) -> None:
        for name in ("old-skill", "omh-old-skill", "/omh-old-skill", "OMH-Old-Skill", "tracker/omh-old-skill", " old-skill/ "):
            with self.subTest(name=name):
                self.assertEqual(retirement_pointer(name), MOVED)
        self.assertEqual(retirement_pointer("omh-gone-skill"), GONE)
        for name in ("", "/", "old", "skill", "old-skill-two", "my old-skill", "code-review"):
            with self.subTest(name=name):
                self.assertEqual(retirement_pointer(name), "")

    def test_a_successor_retired_later_is_followed_and_a_loop_ends(self) -> None:
        self.assertEqual(skill_retirement("older-skill").successor, "omh-code-review")
        self.assertEqual(skill_retirement("loop-a").successor, "")

    def test_the_cli_answers_with_the_pointer(self) -> None:
        with temporary_root() as root:
            homes = ["--omh-home", str(root / "omh"), "--hermes-home", str(root / "hermes")]
            code, _, error = run_cli(["capabilities", "inspect", "omh-old-skill", *homes])
        self.assertNotEqual(code, 0)
        self.assertIn(MOVED, error)
        error = catalog.retired_skill_migration_error("omh-old-skill")
        self.assertEqual((error["message"], error["target_contract_id"]), (MOVED, "code-review"))
        self.assertEqual(catalog.retired_display_names()["omh-gone-skill"], "gone-skill")

    def test_a_failed_skill_view_carries_the_pointer_and_a_successful_one_does_not(self) -> None:
        from omh.plugin_bundle.omh.hooks.result_transforms import _retired_skill_result

        missing = json.dumps({"success": False, "error": "Skill 'omh-old-skill' not found."})
        call = {"tool_name": "skill_view", "args": {"name": "omh-old-skill"}, "result": missing}
        noted = json.loads(_retired_skill_result(call))
        self.assertEqual(noted, {**json.loads(missing), "omh_retired_skill": MOVED})
        for other in (
            {"result": json.dumps({"success": True, "content": "my edited copy"})},  # kept because it was edited
            {"args": {"name": "omh-code-review"}}, {"tool_name": "read_file"}, {"result": "not json"}, {"args": None},
        ):
            with self.subTest(other=other):
                self.assertIsNone(_retired_skill_result({**call, **other}))

    def test_the_plugin_capability_tool_answers_with_the_pointer(self) -> None:
        from omh.plugin_bundle.omh.tools.capability_tool import _standalone_capability_inspect

        with self.assertRaisesRegex(ValueError, "retired in OMH 7.0.4; use `omh-code-review`"):
            _standalone_capability_inspect("omh-old-skill")
        with self.assertRaisesRegex(ValueError, "unknown capability id: nothing-like-it"):
            _standalone_capability_inspect("nothing-like-it")

    def test_an_update_prunes_a_retired_skill_and_names_its_successor(self) -> None:
        from omh.commands import setup as setup_commands

        with temporary_root() as root:
            paths = OmhPaths(omh_home=root / "omh", hermes_home=root / "hermes")
            paths.hermes_home.mkdir(parents=True)
            install_skill_pack(paths, profile="core")
            manifest = read_manifest(paths.manifest_path)
            # `gone-skill` carries a toolkit an install recorded: with no template left, only the table knows its owner.
            for name, files in (("old-skill", ()), ("gone-skill", ("toolkit/scripts/run.py",))):
                directory = paths.skills_dir / "handoff-guide" / f"omh-{name}"
                for relative in ("SKILL.md", *files):
                    (directory / relative).parent.mkdir(parents=True, exist_ok=True)
                    (directory / relative).write_text("shipped\n", encoding="utf-8")
                digest = installer.sha256_file(directory / "SKILL.md")
                manifest["skills"].append({
                    "name": name, "path": f"handoff-guide/omh-{name}/SKILL.md", "sha256": digest,
                    "source": "builtin", "rendered_sha256": digest,
                })
                manifest["support_files"] |= {f"handoff-guide/omh-{name}/{relative}": digest for relative in files}
            (paths.skills_dir / "handoff-guide/omh-old-skill/notes.md").write_text("mine\n", encoding="utf-8")
            paths.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

            result = install_skill_pack(paths, profile="core")

            self.assertEqual([item["retirement"] for item in result["removed_skill_directories"]], [GONE])
            self.assertEqual([item["retirement"] for item in result["prune_skipped_skills"]], [MOVED])
            self.assertFalse((paths.skills_dir / "handoff-guide/omh-gone-skill").exists())
            self.assertFalse([rel for rel in read_manifest(paths.manifest_path)["support_files"] if "gone-skill" in rel])
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                setup_commands._print_install_summary({"skills": [], **result}, command="install", language="en")
            self.assertIn(MOVED, out.getvalue())
            self.assertIn(GONE, out.getvalue())


if __name__ == "__main__":
    unittest.main()
