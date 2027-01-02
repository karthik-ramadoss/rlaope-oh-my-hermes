"""A file a person changed or added in the installed skill pack survives update, prune and removal."""
from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from omh.installer import OmhError
from omh.hashutil import sha256_file
from omh.install import installer, local_files
from omh.installer import install_skill_pack, skill_install_relative_dir
from omh.manifest import read_manifest
from omh.paths import OmhPaths
from omh.skill_pack import SkillReferenceTemplate, builtin_skill_reference_templates, builtin_skill_templates
from omh.commands import setup as setup_commands

SKILL = next(
    template.skill_name for template in builtin_skill_reference_templates()
    if template.skill_name in installer.CORE_PROFILE_SKILLS and template.skill_name not in ("ultrawork", "oh-my-hermes")
)
REFERENCE = next(t for t in builtin_skill_reference_templates() if t.skill_name == SKILL)


class _Home(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.paths = OmhPaths(omh_home=self.root / "omh", hermes_home=self.root / "hermes")
        self.paths.hermes_home.mkdir(parents=True)
        self.rel = f"{skill_install_relative_dir(SKILL).as_posix()}/{REFERENCE.relative_path}"

    @property
    def reference(self) -> Path:
        return self.paths.skills_dir / self.rel

    def install(self, paths: OmhPaths | None = None, **options) -> dict:
        return install_skill_pack(paths or self.paths, **{"profile": "core", **options})

    def release(self, *, reference: str | None = "new release text\n", without: tuple[str, ...] = ()):
        """The next release: `reference` is what it ships for REFERENCE (None: dropped), `without` the skills it retires."""
        references = [
            SkillReferenceTemplate(t.skill_name, t.relative_path, reference)
            if (t.skill_name, t.relative_path) == (SKILL, REFERENCE.relative_path) else t
            for t in builtin_skill_reference_templates()
            if t.skill_name not in without
            and not (reference is None and (t.skill_name, t.relative_path) == (SKILL, REFERENCE.relative_path))
        ]
        templates = [t for t in builtin_skill_templates() if t.name not in without]
        support = [t for t in installer.builtin_skill_support_templates() if t.skill_name not in without]
        stack = contextlib.ExitStack()
        stack.enter_context(patch.object(installer, "builtin_skill_reference_templates", lambda: references))
        stack.enter_context(patch.object(installer, "builtin_skill_templates", lambda: templates))
        stack.enter_context(patch.object(installer, "builtin_skill_support_templates", lambda: support))
        stack.enter_context(patch.object(installer, "CORE_PROFILE_SKILLS", tuple(
            name for name in installer.CORE_PROFILE_SKILLS if name not in without)))
        return stack

    def before_records(self, *, hours_ago: float = 0) -> None:
        """Make the manifest one from before references were recorded, `hours_ago` older than now."""
        manifest = read_manifest(self.paths.manifest_path)
        manifest.pop("reference_files", None)
        if hours_ago:
            stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - hours_ago * 3600))
            manifest["installed_at"] = stamp
        self.paths.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    def summary(self, result: dict, language: str = "en") -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            setup_commands._print_install_summary({"skills": [], **result}, command="install", language=language)
        return out.getvalue()


class ReferenceUpdateTests(_Home):
    def test_an_unedited_reference_is_updated(self) -> None:
        self.install()
        with self.release():
            result = self.install()
        self.assertEqual(self.reference.read_text(encoding="utf-8"), "new release text\n")
        self.assertNotIn("kept_reference_files", result)

    def test_an_edited_reference_stops_the_update_like_an_edited_skill_md(self) -> None:
        self.install()
        self.reference.write_text("my edit\n", encoding="utf-8")
        with self.release():
            with self.assertRaisesRegex(OmhError, f"local modifications detected.*{REFERENCE.relative_path}"):
                self.install()
            self.assertEqual(self.reference.read_text(encoding="utf-8"), "my edit\n")
            preview = self.install(force=True, dry_run=True)
            result = self.install(force=True)
        self.assertEqual(self.reference.read_text(encoding="utf-8"), "new release text\n")
        # --force takes OMH's version, and the edit is set aside and named first.
        self.assertEqual(preview["would_copy_local_files"][0]["files"], [self.rel])
        [copied] = result["copied_local_files"]
        self.assertEqual((copied["reason"], copied["files"]), ("forced", [self.rel]))
        self.assertEqual((Path(copied["to"]) / self.rel).read_text(encoding="utf-8"), "my edit\n")
        self.assertIn(copied["to"], self.summary(result))
        self.assertIn(self.rel, self.summary(result))

    def test_force_over_a_hand_edited_skill_md_sets_it_aside_too(self) -> None:
        self.install()
        skill = self.paths.skills_dir / skill_install_relative_dir(SKILL) / "SKILL.md"
        skill.write_text("my own rules\n", encoding="utf-8")
        [copied] = self.install(force=True)["copied_local_files"]
        rel = skill.relative_to(self.paths.skills_dir)
        self.assertEqual((Path(copied["to"]) / rel).read_text(encoding="utf-8"), "my own rules\n")
        self.assertNotIn("copied_local_files", self.install(force=True))

    def test_nothing_is_written_or_removed_through_a_linked_folder(self) -> None:
        for shipped in ("new release text\n", None):
            for force in (False, True):
                with self.subTest(shipped=shipped, force=force):
                    self.setUp()
                    self.install()
                    folder = self.reference.parent
                    outside = self.root / "outside"
                    folder.rename(outside)
                    try:
                        folder.symlink_to(outside, target_is_directory=True)
                    except OSError:
                        self.skipTest("symlinks unavailable")
                    before = {path.name: path.read_bytes() for path in outside.iterdir()}
                    with self.release(reference=shipped):
                        result = self.install(force=force)
                    self.assertEqual({path.name: path.read_bytes() for path in outside.iterdir()}, before)
                    self.assertTrue(folder.is_symlink())
                    self.assertIn({"path": self.rel, "reason": "behind_a_link"}, result["kept_reference_files"])
                    self.assertIn(self.rel, self.summary(result))

    def test_a_folder_where_a_file_goes_stops_before_anything_is_written(self) -> None:
        skill = skill_install_relative_dir(SKILL)
        for force in (False, True):
            for blocked in (self.rel, f"{skill.as_posix()}/SKILL.md"):
                with self.subTest(force=force, blocked=blocked):
                    self.setUp()
                    self.install()
                    target = self.paths.skills_dir / blocked
                    target.unlink()
                    target.mkdir()
                    (target / "mine.txt").write_text("mine\n", encoding="utf-8")
                    manifest = self.paths.manifest_path.read_bytes()
                    with self.release(), self.assertRaisesRegex(OmhError, f"{re.escape(str(target))}.*is a folder"):
                        self.install(force=force)
                    self.assertEqual((target / "mine.txt").read_text(encoding="utf-8"), "mine\n")
                    self.assertEqual(self.paths.manifest_path.read_bytes(), manifest)
                    if blocked != self.rel:
                        self.assertNotEqual(self.reference.read_text(encoding="utf-8"), "new release text\n")

    def test_a_file_where_the_reference_folder_goes_stops_cleanly(self) -> None:
        self.install()
        shutil.rmtree(self.reference.parent)
        self.reference.parent.write_text("mine\n", encoding="utf-8")
        with self.assertRaisesRegex(OmhError, f"{re.escape(str(self.reference.parent))}.*is not a folder"):
            self.install()

    def test_a_7_0_3_reference_is_updated_after_reconcile_or_a_changed_time(self) -> None:
        self.install()
        self.reference.write_text("7.0.3 text\n", encoding="utf-8")
        self.before_records(hours_ago=5)
        manifest = read_manifest(self.paths.manifest_path)
        manifest["reconciled_skills"] = []
        self.paths.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with patch.object(local_files, "released_hashes", lambda: {self.rel: sha256_file(self.reference)}), self.release():
            result = self.install()
        self.assertEqual(self.reference.read_text(encoding="utf-8"), "new release text\n")
        self.assertNotIn("kept_reference_files", result)

    def test_a_reference_linked_elsewhere_by_the_person_is_an_edit(self) -> None:
        self.install()
        mine = self.root / "mine.md"
        mine.write_bytes(self.reference.read_bytes())
        self.reference.unlink()
        try:
            self.reference.symlink_to(mine)
        except OSError:
            self.skipTest("symlinks unavailable")
        with self.release(), self.assertRaisesRegex(OmhError, "local modifications detected"):
            self.install()
        self.assertTrue(self.reference.is_symlink())

    def test_a_persons_file_where_a_new_reference_goes_is_kept_and_named(self) -> None:
        with self.release(reference=None):
            self.install()
        self.reference.parent.mkdir(parents=True, exist_ok=True)
        self.reference.write_text("mine\n", encoding="utf-8")
        for _ in range(2):  # every install says so, not only the first
            with self.release():
                result = self.install()
            self.assertEqual(self.reference.read_text(encoding="utf-8"), "mine\n")
            self.assertEqual(result["kept_reference_files"], [{"path": self.rel, "reason": "not_recorded"}])
            self.assertIn(f"Kept {self.rel} as it is", self.summary(result))

    def test_a_dropped_reference_goes_only_while_unedited(self) -> None:
        for edited in (False, True):
            with self.subTest(edited=edited):
                self.install(force=True)
                if edited:
                    self.reference.write_text("my edit\n", encoding="utf-8")
                with self.release(reference=None):
                    result = self.install()
                self.assertEqual(self.reference.exists(), edited)
                self.assertEqual(
                    result.get("kept_reference_files", []),
                    [{"path": self.rel, "reason": "edited_and_no_longer_shipped"}] if edited else [],
                )

    def test_an_older_manifest_updates_what_nobody_touched_and_keeps_what_someone_did(self) -> None:
        self.install()
        self.before_records()
        with self.release():
            self.assertNotIn("kept_reference_files", self.install())
        self.assertEqual(self.reference.read_text(encoding="utf-8"), "new release text\n")

        # Touched after that install: OMH cannot tell, so the file stays and the output says so.
        self.before_records(hours_ago=1)
        self.reference.write_text("my edit\n", encoding="utf-8")
        with self.release(reference="a later release\n"):
            result = self.install()
        self.assertEqual(self.reference.read_text(encoding="utf-8"), "my edit\n")
        self.assertIn({"path": self.rel, "reason": "not_recorded"}, result["kept_reference_files"])

    def test_doctor_names_an_edited_reference(self) -> None:
        from omh.maintenance.doctor import run_doctor

        self.install()
        self.reference.write_text("my edit\n", encoding="utf-8")
        [check] = [check for check in run_doctor(self.paths) if check.name == "local_modifications"]
        self.assertFalse(check.ok)
        self.assertIn(self.rel, check.message)


class RetiredSkillPruneTests(_Home):
    def setUp(self) -> None:
        super().setUp()
        self.install(profile="full")
        self.directory = self.reference.parents[len(Path(REFERENCE.relative_path).parts) - 1]

    def retire(self, **options) -> dict:
        with self.release(without=(SKILL,)):
            return self.install(profile="full", **options)

    def assert_left(self, result: dict, *names: str) -> None:
        prefix = skill_install_relative_dir(SKILL).as_posix()
        # By path: a retired skill is recorded by its directory name from the second install on.
        [item] = [item for item in result["prune_skipped_skills"] if item["path"] == f"{prefix}/SKILL.md"]
        self.assertEqual((item["reason"], item["files"]), ("holds_local_files", [f"{prefix}/{name}" for name in names]))
        self.assertIn(f"{prefix}/{names[0]}", self.summary(result))
        self.assertNotIn(SKILL, result["pruned_skills"])

    def test_an_untouched_retired_skill_is_removed(self) -> None:
        (self.directory / ".DS_Store").write_bytes(b"finder")
        result = self.retire()
        self.assertIn(SKILL, result["pruned_skills"])
        self.assertFalse(self.directory.exists())
        self.assertFalse([rel for rel in read_manifest(self.paths.manifest_path)["reference_files"] if rel == self.rel])

    def test_an_edited_reference_keeps_the_directory_until_force(self) -> None:
        self.reference.write_text("my edit\n", encoding="utf-8")
        for _ in range(2):
            self.assert_left(self.retire(), str(REFERENCE.relative_path))
            self.assertEqual(self.reference.read_text(encoding="utf-8"), "my edit\n")
        result = self.retire(force=True)
        self.assertFalse(self.directory.exists())
        self.assertEqual(result["force_pruned_skills"][0]["reason"], "holds_local_files")
        [copied] = result["copied_local_files"]
        self.assertEqual((copied["reason"], copied["files"]), ("forced", [self.rel]))
        self.assertEqual((Path(copied["to"]) / self.rel).read_text(encoding="utf-8"), "my edit\n")

    def test_the_forced_removal_line_gives_the_real_reason(self) -> None:
        (self.directory / "notes.md").write_text("mine\n", encoding="utf-8")
        for language in ("en", "ko", "ja", "zh"):
            if language != "en":
                self.install(profile="full")
                (self.directory / "notes.md").write_text(f"mine {language}\n", encoding="utf-8")
            summary = self.summary(self.retire(force=True), language)
            [line] = [line for line in summary.splitlines() if "--force" in line and "omh-" in line and "notes.md" in line
                      and "local-skill-files" not in line]
            self.assertNotIn("SKILL.md changed", line)
            self.assertNotIn("ledger", line)

    def test_an_added_file_keeps_the_directory(self) -> None:
        (self.directory / "notes.md").write_text("weeks of work\n", encoding="utf-8")
        self.assert_left(self.retire(), "notes.md")
        self.assertEqual((self.directory / "notes.md").read_text(encoding="utf-8"), "weeks of work\n")

    def test_strict_security_keeps_it_under_force(self) -> None:
        (self.directory / "notes.md").write_text("mine\n", encoding="utf-8")
        with patch.dict(os.environ, {"OMH_SECURITY": "strict"}):
            self.assert_left(self.retire(force=True), "notes.md")

    def test_an_untouched_retired_skill_from_7_0_3_is_removed(self) -> None:
        # 7.0.3 recorded no reference hash, so the frozen list of what it shipped says these are OMH's.
        self.before_records()
        prefix = skill_install_relative_dir(SKILL).as_posix()
        shipped = {
            path.relative_to(self.paths.skills_dir).as_posix(): sha256_file(path)
            for path in self.directory.rglob("*") if path.is_file()
        }
        with patch.object(local_files, "released_hashes", lambda: shipped):
            result = self.retire()
            self.assertIn(SKILL, result["pruned_skills"])
            self.assertFalse(self.directory.exists())
            # The same path with other text is still the person's.
            self.install(profile="full", force=True)
            self.before_records()
            self.reference.write_text("my edit\n", encoding="utf-8")
            result = self.retire()
        [item] = [item for item in result["prune_skipped_skills"] if item["path"] == f"{prefix}/SKILL.md"]
        self.assertEqual(item["files"], [self.rel])

    def test_a_retired_skill_no_record_covers_is_kept_and_named(self) -> None:
        self.before_records()
        with patch.object(local_files, "released_hashes", lambda: {}):
            result = self.retire()
        self.assertTrue(self.reference.is_file())
        [item] = [item for item in result["prune_skipped_skills"] if item["name"] == SKILL]
        self.assertEqual(item["reason"], "holds_local_files")
        self.assertIn(self.rel, item["files"])

    def test_a_category_left_empty_by_retirement_is_still_pruned(self) -> None:
        names = {t.name for t in builtin_skill_templates()}
        emptied = tuple(name for name in names if installer._hermes_skill_category(name) == "handoff-guide")
        self.assertEqual(len(emptied), 3)
        edited = self.paths.skills_dir / skill_install_relative_dir(emptied[0]) / "notes.md"
        edited.write_text("mine\n", encoding="utf-8")
        with self.release(without=emptied):
            result = self.install(profile="full")
        self.assertEqual(set(result["pruned_skills"]), set(emptied[1:]))
        self.assertTrue(edited.is_file())

    def test_every_category_in_use_is_one_the_pruner_will_still_know(self) -> None:
        from omh.skills.catalog import RENDERED_HERMES_CATEGORIES, hermes_skill_categories

        self.assertLessEqual(set(hermes_skill_categories()), RENDERED_HERMES_CATEGORIES)


class SupersededGenerationTests(_Home):
    """A staged update renders into a new generation, and a later update deletes the old one whole."""

    def generation(self, number: int) -> OmhPaths:
        return OmhPaths(
            omh_home=self.paths.omh_home, hermes_home=self.paths.hermes_home,
            managed_skills_dir=self.root / "generations" / f"gen-{number}" / "skills",
        )

    def test_edited_and_added_files_are_copied_out_and_named(self) -> None:
        first, second, third = (self.generation(number) for number in (1, 2, 3))
        self.install(first)
        skill_dir = skill_install_relative_dir(SKILL).as_posix()
        (first.skills_dir / self.rel).write_text("my edit\n", encoding="utf-8")
        (first.skills_dir / skill_dir / "notes.md").write_text("mine\n", encoding="utf-8")
        with (first.skills_dir / skill_dir / "SKILL.md").open("a", encoding="utf-8") as handle:
            handle.write("my line\n")
        own = first.skills_dir / "my-own" / "SKILL.md"
        own.parent.mkdir()
        own.write_text("my own skill\n", encoding="utf-8")

        preview = self.install(second, dry_run=True)
        self.assertEqual(len(preview["would_copy_local_files"][0]["files"]), 4)
        self.assertFalse((self.paths.omh_home / "local-skill-files").exists())
        result = self.install(second)

        kept = self.paths.omh_home / "local-skill-files" / "gen-1"
        self.assertEqual(
            sorted(result["copied_local_files"][0]["files"]),
            sorted([self.rel, f"{skill_dir}/SKILL.md", f"{skill_dir}/notes.md", "my-own/SKILL.md"]),
        )
        for rel in result["copied_local_files"][0]["files"]:
            self.assertEqual((kept / rel).read_bytes(), (first.skills_dir / rel).read_bytes())
        self.assertIn(str(kept), self.summary(result))
        self.assertEqual((second.skills_dir / self.rel).read_text(encoding="utf-8"), REFERENCE.content)
        # Nothing changed in the second generation, so nothing is copied out of it.
        self.assertNotIn("copied_local_files", self.install(third))

    def test_a_persons_skill_recorded_before_render_marks_is_copied_too(self) -> None:
        first = self.generation(1)
        self.install(first)
        own = first.skills_dir / "my-own" / "SKILL.md"
        own.parent.mkdir()
        own.write_text("my own skill\n", encoding="utf-8")
        self.install(first)
        manifest = read_manifest(self.paths.manifest_path)
        for key in ("render_marks", "reference_files", "prune_skipped_skills"):
            manifest.pop(key, None)
        for record in manifest["skills"]:
            record.pop("rendered_sha256", None)
        self.paths.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        result = self.install(self.generation(2))
        self.assertEqual(result["copied_local_files"][0]["files"], ["my-own/SKILL.md"])

    def test_a_released_skill_the_person_put_back_is_copied_and_named(self) -> None:
        # The bytes are 7.0.3's, but this manifest says OMH did not render that folder: the person did it.
        whole = self.generation(9)
        self.install(whole)
        folder = skill_install_relative_dir(SKILL)
        shipped = {
            path.relative_to(whole.skills_dir).as_posix(): sha256_file(path)
            for path in (whole.skills_dir / folder).rglob("*") if path.is_file()
        }
        self.paths.manifest_path.unlink()
        first, second, third = (self.generation(number) for number in (1, 2, 3))
        with self.release(without=(SKILL,)), patch.object(local_files, "released_hashes", lambda: shipped):
            self.install(first)
            shutil.copytree(whole.skills_dir / folder, first.skills_dir / folder)
            result = self.install(second)
            [copied] = result["copied_local_files"]
            self.assertEqual(copied["files"], sorted(shipped))
            self.assertTrue((Path(copied["to"]) / self.rel).is_file())
            self.assertIn(self.rel.split("/references/")[0], self.summary(result))
            # Nor does an in-place install's record of it, which carries no render mark, make it OMH's.
            shutil.copytree(whole.skills_dir / folder, second.skills_dir / folder)
            self.install(second)
            self.assertTrue((second.skills_dir / self.rel).is_file())
            [copied] = self.install(third)["copied_local_files"]
            self.assertEqual(copied["files"], sorted(shipped))

    def test_a_missing_manifest_still_copies_out_of_the_active_generation(self) -> None:
        root = self.root / "managed"

        def generation(name: str) -> OmhPaths:
            return OmhPaths(
                omh_home=self.paths.omh_home, hermes_home=self.paths.hermes_home,
                managed_skills_dir=root / "generations" / name / "skills",
            )
        first = generation("gen-1")
        self.install(first)
        (first.skills_dir / self.rel).write_text("my edit\n", encoding="utf-8")
        self.paths.manifest_path.unlink()
        with patch.object(
            installer, "managed_command_generations_dir", lambda: root / "generations"
        ), patch.object(installer, "managed_current_workflow_pack_dir", lambda: root / "generations/gen-1/skills"):
            result = self.install(generation("gen-2"))
        [copied] = result["copied_local_files"]
        self.assertEqual(copied["files"], [self.rel])
        self.assertEqual((Path(copied["to"]) / self.rel).read_text(encoding="utf-8"), "my edit\n")

    def test_a_copy_already_there_is_never_overwritten(self) -> None:
        first, second = self.generation(1), self.generation(2)
        self.install(first)
        earlier = self.paths.omh_home / "local-skill-files" / "gen-1" / self.rel
        earlier.parent.mkdir(parents=True)
        earlier.write_text("an earlier copy\n", encoding="utf-8")
        (first.skills_dir / self.rel).write_text("my edit\n", encoding="utf-8")
        result = self.install(second)
        self.assertEqual(earlier.read_text(encoding="utf-8"), "an earlier copy\n")
        copied = Path(result["copied_local_files"][0]["to"]) / self.rel
        self.assertEqual(copied.read_text(encoding="utf-8"), "my edit\n")


class RemovalTests(_Home):
    def test_uninstall_keeps_an_edited_reference_and_removes_the_rest(self) -> None:
        self.install()
        other = next(
            rel for rel in read_manifest(self.paths.manifest_path)["reference_files"] if rel != self.rel
        )
        self.reference.write_text("my edit\n", encoding="utf-8")
        installer.uninstall_skill_pack(self.paths, remove_files=True)
        self.assertEqual(self.reference.read_text(encoding="utf-8"), "my edit\n")
        self.assertFalse((self.paths.skills_dir / other).exists())

    def test_uninstall_removes_a_reference_an_older_release_wrote(self) -> None:
        with self.release(reference="older text\n"):
            self.install()
        self.assertEqual(
            read_manifest(self.paths.manifest_path)["reference_files"][self.rel], sha256_file(self.reference)
        )
        installer.uninstall_skill_pack(self.paths, remove_files=True)
        self.assertFalse(self.reference.exists())

    def test_reconcile_carries_the_records(self) -> None:
        self.install(profile="full")
        before = read_manifest(self.paths.manifest_path)["reference_files"]
        installer.reconcile_skill_profile(self.paths)
        after = read_manifest(self.paths.manifest_path)["reference_files"]
        self.assertTrue(after)
        self.assertLess(after.items(), before.items())

    def linked_category(self, name: str) -> Path:
        """Install everything, then move `name`'s category out of the pack and link it back."""
        self.install(profile="full")
        category = (self.paths.skills_dir / skill_install_relative_dir(name)).parent
        outside = self.root / "outside"
        category.rename(outside)
        try:
            category.symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("symlinks unavailable")
        return outside

    def test_reconcile_never_removes_through_a_linked_category(self) -> None:
        outside = self.linked_category("content-operator")
        before = sorted(path.as_posix() for path in outside.rglob("*"))
        installer.reconcile_skill_profile(self.paths)
        self.assertEqual(sorted(path.as_posix() for path in outside.rglob("*")), before)

    def test_force_leaves_a_retired_skill_in_a_linked_category_alone(self) -> None:
        outside = self.linked_category("content-operator")
        before = sorted(path.as_posix() for path in outside.rglob("*"))
        with self.release(without=("content-operator",)):
            self.install(profile="full", force=True)
        self.assertEqual(sorted(path.as_posix() for path in outside.rglob("*")), before)


class DamagedReleasedPackTests(_Home):
    def test_a_missing_or_damaged_table_stops_the_install_before_it_writes(self) -> None:
        self.install()
        before = {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        table = self.root / "table.sha256"
        for content in (None, b"", b"\xff\xfe", b"not a hash  some/path\n"):
            with self.subTest(content=content):
                if content is not None:
                    table.write_bytes(content)
                local_files.released_hashes.cache_clear()
                self.addCleanup(local_files.released_hashes.cache_clear)
                with patch.object(local_files, "RELEASED_PACK", table), self.release(), self.assertRaisesRegex(
                    OmhError, f"{re.escape(str(table))}.*reinstall OMH"
                ):
                    self.install()
                table.unlink(missing_ok=True)
                self.assertEqual({path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}, before)


class ReleasedPackTests(unittest.TestCase):
    def test_the_table_is_a_sorted_list_of_hashes(self) -> None:
        table = local_files.released_hashes()
        self.assertEqual(list(table), sorted(table))
        for path, digest in table.items():
            self.assertRegex(digest, r"^[0-9a-f]{64}$", path)
        self.assertTrue([path for path in table if "/references/" in path])

    def test_the_table_is_what_the_tag_installs(self) -> None:
        root = Path(__file__).resolve().parents[1]
        found = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", "v7.0.3^{commit}"], cwd=root, capture_output=True, check=False
        )
        if found.returncode:
            self.skipTest("the v7.0.3 tag is not in this checkout")
        done = subprocess.run(
            [sys.executable, "tools/freeze_released_pack.py", "--check"], cwd=root, capture_output=True, text=True, check=False
        )
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
