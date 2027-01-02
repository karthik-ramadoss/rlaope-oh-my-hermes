"""Update refreshes only an installed user Agent Skills pack, without taking ownership."""
from __future__ import annotations

from contextlib import ExitStack
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from _cli_harness import run_cli
from _platform_support import requires_posix
from omh.commands import setup
from omh.install import agent_skills_projection as projection
from omh.paths import OmhPaths


class UpdateAgentSkillsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name).resolve()
        self.target = self.home / ".agents/skills"
        self.mirror = self.home / ".claude/skills"
        # Small catalog; the real install, receipt, preflight and status paths run.
        self.files = {"omh-demo/SKILL.md": "current guidance\n",
                      "omh-demo/toolkit/helper.py": "print('helper')\n"}
        self.catalog = patch.object(projection, "agent_skill_files", return_value=self.files)
        self.catalog.start()
        self.addCleanup(self.catalog.stop)

    def _old_pack(self, *, mirrored=False):
        projection.install_agent_skills(self.target, mirror=self.mirror if mirrored else None)
        path = self.target / projection.MANIFEST_NAME
        manifest = json.loads(path.read_text())
        manifest["catalog_revision"] = "old-revision"
        path.write_text(json.dumps(manifest), encoding="utf-8")

    def _snapshot(self):
        return {path.relative_to(self.home): (path.read_bytes(), path.stat().st_mtime_ns)
                for path in self.home.rglob("*") if path.is_file()}

    def _update(self, *options, output_json=True):
        # Exercise cmd_update through the CLI, isolating the other update phases.
        with ExitStack() as stack:
            stack.enter_context(patch.object(Path, "home", return_value=self.home))
            stack.enter_context(patch.dict("os.environ", {"OMH_AGENT_SKILLS_HOME": str(self.home)}))
            stack.enter_context(patch.object(setup, "_command_package_self_update_plan", return_value={}))
            stack.enter_context(patch.object(setup, "cmd_install", return_value=0))
            stack.enter_context(patch.object(setup, "_paths", return_value=OmhPaths(
                omh_home=self.home / ".omh", hermes_home=self.home / ".hermes")))
            stack.enter_context(patch.object(setup, "_bootstrap_tui_surface", return_value={}))
            stack.enter_context(patch.object(setup, "_refresh_installed_menubar_app", return_value=None))
            stack.enter_context(patch.object(setup, "_refresh_tui_home", return_value=None))
            profiles = stack.enter_context(patch.object(setup, "_sync_hermes_profiles", return_value=[]))
            stack.enter_context(patch.object(setup, "refresh_skill_dir_caches", return_value=[]))
            stack.enter_context(patch.object(setup, "managed_current_workflow_pack_dir", return_value=None))
            stack.enter_context(patch.object(setup, "gateway_restart_hints", return_value=[]))
            stack.enter_context(patch.object(setup, "_registration_ambiguity_lines", return_value=[]))
            result = run_cli(["update", *options], output_json=output_json)
            profiles.assert_called_once()
            return result

    def test_refreshes_old_single_target_and_preserves_unrelated_files(self):
        self._old_pack()
        personal = self.target / "personal/SKILL.md"
        personal.parent.mkdir()
        personal.write_text("personal guidance", encoding="utf-8")
        repo = self.home / "repo/.agents/skills/foreign.md"
        repo.parent.mkdir(parents=True)
        repo.write_text("repo pack", encoding="utf-8")
        before = {path: path.read_bytes() for path in (personal, repo)}
        result = projection.refresh_installed_agent_skills(self.home, dry_run=False)
        self.assertEqual(result["projection_before"], "stale")
        self.assertEqual(result["projection_after"], "fresh")
        self.assertEqual(result["target_dirs"], [str(self.target)])
        self.assertEqual(json.loads((self.target / projection.MANIFEST_NAME).read_text())["target_dirs"], ["."])
        self.assertFalse(self.mirror.exists())
        for path, content in before.items():
            self.assertEqual(path.read_bytes(), content)

    def test_refreshes_mirrored_receipt_as_two_roots(self):
        self._old_pack(mirrored=True)
        result = projection.refresh_installed_agent_skills(self.home, dry_run=False)
        self.assertEqual(result["target_dirs"], [str(self.target), str(self.mirror)])
        self.assertEqual(result["projection_after"], "fresh")
        self.assertEqual((self.target / projection.MANIFEST_NAME).read_bytes(),
                         (self.mirror / projection.MANIFEST_NAME).read_bytes())

    def test_dry_run_reports_roots_and_writes_nothing(self):
        self._old_pack()
        before = self._snapshot()
        result = projection.refresh_installed_agent_skills(self.home, dry_run=True)
        self.assertEqual(result, {"would_refresh": [str(self.target)], "mirror_skipped": False})
        status, stdout, stderr = self._update("--dry-run")
        self.assertEqual(status, 0, stderr)
        self.assertEqual(json.loads(stdout)["agent_skills"], result)
        self.assertEqual(self._snapshot(), before)

    def test_absent_pack_is_not_created(self):
        for dry_run in (True, False):
            self.assertIsNone(projection.refresh_installed_agent_skills(self.home, dry_run=dry_run))
        status, stdout, stderr = self._update()
        self.assertEqual(status, 0, stderr)
        self.assertIsNone(json.loads(stdout)["agent_skills"])
        status, stdout, stderr = self._update(output_json=False)
        self.assertEqual(status, 0, stderr)
        self.assertNotIn("Agent Skills (Codex/.agents)", stdout)
        self.assertFalse((self.home / ".agents").exists())

    def test_cmd_update_refreshes_and_prints_file_count(self):
        self._old_pack()
        status, stdout, stderr = self._update()
        self.assertEqual(status, 0, stderr)
        result = json.loads(stdout)["agent_skills"]
        self.assertEqual((result["projection_before"], result["projection_after"]), ("stale", "fresh"))
        status, stdout, stderr = self._update(output_json=False)
        self.assertEqual(status, 0, stderr)
        self.assertIn("Agent Skills (Codex/.agents): already up to date", stdout)

    def test_refreshed_files_counts_only_changed_files(self):
        self._old_pack()
        edited = self.target / "omh-demo/SKILL.md"
        edited.write_text("my edit\n", encoding="utf-8")
        # Kept and named; the rest of the pack is updated, and the next run says it again.
        for refreshed in (0, 0):
            result = projection.refresh_installed_agent_skills(self.home, dry_run=False)
            self.assertEqual((result["kept_local_files"], result["refreshed_files"]), ([str(edited.resolve())], refreshed))
            self.assertEqual(edited.read_text(encoding="utf-8"), "my edit\n")
        edited.unlink()
        result = projection.refresh_installed_agent_skills(self.home, dry_run=False)
        self.assertEqual(result["refreshed_files"], 1)
        fresh_before = self._snapshot()
        again = projection.refresh_installed_agent_skills(self.home, dry_run=False)
        self.assertEqual(again["refreshed_files"], 0)
        self.assertEqual((again["projection_before"], again["projection_after"]), ("fresh", "fresh"))
        self.assertEqual(self._snapshot(), fresh_before)

    def test_mirrored_receipt_through_a_symlinked_home_refreshes(self):
        # `omh install --scope user` records resolved roots; a HOME reached
        # through a symlink must still match them (verifier finding 1).
        self._old_pack(mirrored=True)
        link = Path(self.temporary.name + "-link")
        link.symlink_to(self.home, target_is_directory=True)
        self.addCleanup(link.unlink)
        with patch.dict("os.environ", {projection.USER_HOME_ENV: str(link)}):
            home = projection.agent_skills_user_home()
            result = projection.refresh_installed_agent_skills(home, dry_run=False)
        self.assertEqual(result["target_dirs"], [str(self.target), str(self.mirror)])
        self.assertEqual(result["projection_after"], "fresh")

    def test_removed_mirror_is_not_recreated(self):
        self._old_pack(mirrored=True)
        for path in sorted(self.mirror.rglob("*"), reverse=True):
            path.unlink() if path.is_file() else path.rmdir()
        self.mirror.rmdir()
        dry = projection.refresh_installed_agent_skills(self.home, dry_run=True)
        self.assertEqual(dry, {"would_refresh": [str(self.target)], "mirror_skipped": True})
        result = projection.refresh_installed_agent_skills(self.home, dry_run=False)
        self.assertTrue(result["mirror_skipped"])
        self.assertEqual(result["projection_after"], "fresh")
        self.assertFalse(self.mirror.exists())
        self.assertEqual(json.loads((self.target / projection.MANIFEST_NAME).read_text())["target_dirs"], ["."])

    def test_receipt_naming_a_foreign_mirror_is_refused(self):
        self._old_pack(mirrored=True)
        path = self.target / projection.MANIFEST_NAME
        manifest = json.loads(path.read_text())
        manifest["target_dirs"] = [str(self.target), str(self.home / "elsewhere")]
        path.write_text(json.dumps(manifest), encoding="utf-8")
        before = self._snapshot()
        with self.assertRaises(ValueError):
            projection.refresh_installed_agent_skills(self.home, dry_run=False)
        self.assertEqual(self._snapshot(), before)
        self.assertFalse((self.home / "elsewhere").exists())

    def test_an_edited_file_is_kept_and_named_and_the_update_still_passes(self):
        # Any failure exit here rolls a staged update back, so one edit would block every update.
        self._old_pack()
        edited = self.target / "omh-demo/toolkit/helper.py"
        edited.write_text("local edit", encoding="utf-8")
        self.files["omh-demo/SKILL.md"] += "\nnew release text\n"
        status, stdout, stderr = self._update()
        self.assertEqual(status, 0, stderr)
        payload = json.loads(stdout)
        self.assertEqual((payload["status"], payload["failures"]), ("ok", []))
        self.assertEqual(payload["agent_skills"]["kept_local_files"], [str(edited)])
        self.assertEqual(edited.read_text(encoding="utf-8"), "local edit")
        self.assertIn("new release text", (self.target / "omh-demo/SKILL.md").read_text(encoding="utf-8"))
        status, stdout, stderr = self._update(output_json=False)
        self.assertEqual(status, 0, stderr)
        self.assertIn(f"Kept {edited}", stdout + stderr)

    def test_files_from_an_interrupted_update_are_not_edits(self):
        self._old_pack()
        write, done = projection.atomic_write_text, []
        for name in self.files:
            self.files[name] = f"interrupted release {name}\n"

        def cut_off(path, text):
            if path.name != projection.PENDING_NAME:
                done.append(path)
            if len(done) > 2:
                raise OSError("cut off")
            write(path, text)

        with patch.object(projection, "atomic_write_text", cut_off), self.assertRaises(OSError):
            projection.refresh_installed_agent_skills(self.home, dry_run=False)
        for name in self.files:
            self.files[name] = f"next release {name}\n"
        result = projection.refresh_installed_agent_skills(self.home, dry_run=False)
        self.assertEqual((result["kept_local_files"], result["projection_after"]), ([], "fresh"))
        self.assertFalse((self.target / projection.PENDING_NAME).exists())

    def _kept(self, *paths):
        """Update passes, names each of `paths` in the result and the output, and brings the rest up to date."""
        for release in ("one", "two"):
            self.files["omh-demo/SKILL.md"] = f"release {release}\n"
            status, stdout, stderr = self._update()
            self.assertEqual(status, 0, stderr)
            result = json.loads(stdout)["agent_skills"]
            self.assertEqual(result["kept_local_files"], [str(path) for path in paths])
            self.assertEqual((self.target / "omh-demo/SKILL.md").read_text(encoding="utf-8"), f"release {release}\n")
        status, stdout, stderr = self._update(output_json=False)
        self.assertEqual(status, 0, stderr)
        for path in paths:
            self.assertEqual(stdout.count(f"Kept {path}: "), 1, stdout)
        self.assertNotIn("already up to date", stdout)

    def _link(self, link, outside):
        try:
            link.symlink_to(outside, target_is_directory=outside.is_dir())
        except OSError:
            self.skipTest("symlinks unavailable")

    def test_a_persons_file_where_a_new_skill_goes_is_kept_and_named(self):
        self._old_pack()
        self.files["omh-new/SKILL.md"] = "new skill\n"
        own = self.target / "omh-new/SKILL.md"
        own.parent.mkdir()
        own.write_text("personal skill", encoding="utf-8")
        self._kept(own)
        self.assertEqual(own.read_text(encoding="utf-8"), "personal skill")
        # Retired again: still the person's.
        del self.files["omh-new/SKILL.md"]
        projection.refresh_installed_agent_skills(self.home, dry_run=False)
        self.assertEqual(own.read_text(encoding="utf-8"), "personal skill")

    def test_a_file_where_a_folder_goes_and_a_folder_where_a_file_goes_are_kept(self):
        self._old_pack()
        self.files |= {"omh-a/SKILL.md": "a\n", "omh-a/references/x.md": "x\n", "omh-b/SKILL.md": "b\n"}
        (self.target / "omh-a").write_text("mine", encoding="utf-8")
        (self.target / "omh-b/SKILL.md").mkdir(parents=True)
        self._kept(self.target / "omh-a", self.target / "omh-b/SKILL.md")
        self.assertEqual((self.target / "omh-a").read_text(encoding="utf-8"), "mine")

    def test_nothing_is_written_or_deleted_through_a_linked_folder_or_file(self):
        self.files |= {"omh-linked/SKILL.md": "old\n", "omh-linked/references/gone.md": "old\n", "omh-file/SKILL.md": "old\n"}
        self._old_pack()
        outside = self.home / "outside"
        (self.target / "omh-linked").rename(outside)
        self._link(self.target / "omh-linked", outside)
        other = self.home / "other.md"
        (self.target / "omh-file/SKILL.md").rename(other)
        self._link(self.target / "omh-file/SKILL.md", other)
        before = {path: path.read_bytes() for path in [other, *outside.rglob("*")] if path.is_file()}
        self.files["omh-linked/SKILL.md"] = self.files["omh-file/SKILL.md"] = "new\n"
        del self.files["omh-linked/references/gone.md"]
        linked = [self.target / "omh-file/SKILL.md", self.target / "omh-linked"]
        self._kept(*linked)
        # The whole skills retire: still nothing goes through the links.
        del self.files["omh-linked/SKILL.md"], self.files["omh-file/SKILL.md"]
        result = projection.refresh_installed_agent_skills(self.home, dry_run=False)
        self.assertEqual(result["kept_local_files"], [str(path) for path in linked])
        self.assertEqual({path: path.read_bytes() for path in [other, *outside.rglob("*")] if path.is_file()}, before)
        self.assertTrue(all(path.is_symlink() for path in linked))

    def test_a_linked_skills_folder_is_left_alone_and_named(self):
        for mirrored, where in ((False, ".agents/skills"), (False, ".agents"), (True, ".claude/skills"), (True, ".claude")):
            with self.subTest(linked=where):
                self.setUp()
                linked = self.home / where
                self._old_pack(mirrored=mirrored)
                outside = self.home / "outside"
                linked.rename(outside)
                self._link(linked, outside)
                self.files["omh-demo/SKILL.md"] = "new release\n"
                before = {path: path.read_bytes() for path in outside.rglob("*") if path.is_file()}
                for flag in ("--dry-run", None):
                    status, stdout, stderr = self._update(*([flag] if flag else []))
                    self.assertEqual(status, 0, stderr)
                    self.assertEqual(json.loads(stdout)["agent_skills"]["kept_local_files"], [str(linked)])
                self.assertEqual({path: path.read_bytes() for path in outside.rglob("*") if path.is_file()}, before)
                if mirrored:
                    self.assertEqual((self.target / "omh-demo/SKILL.md").read_text(encoding="utf-8"), "new release\n")

    def test_io_error_is_a_failure_row(self):
        with patch.object(projection, "refresh_installed_agent_skills", side_effect=OSError("read failed")):
            status, stdout, _ = self._update()
        self.assertEqual(status, 1)
        self.assertEqual(json.loads(stdout)["failures"], [{"phase": "agent_skills", "error": "OSError: read failed"}])


class AgentSkillsUserHomeTests(unittest.TestCase):
    def test_override_env_wins_and_empty_falls_back_to_user_home(self):
        with TemporaryDirectory() as raw:
            tmp = str(Path(raw).resolve())
            with patch.dict("os.environ", {"OMH_AGENT_SKILLS_HOME": raw}):
                self.assertEqual(projection.agent_skills_user_home(), Path(tmp))
            with patch.dict("os.environ", {"OMH_AGENT_SKILLS_HOME": "  "}), \
                    patch.object(Path, "home", return_value=Path(tmp) / "user"):
                self.assertEqual(projection.agent_skills_user_home(), Path(tmp) / "user")

    @requires_posix  # Windows CI's temp root sits under the user profile, as test_home_isolation notes.
    def test_test_process_never_points_at_the_real_user_pack(self):
        real = Path("~").expanduser().resolve()
        self.assertFalse(projection.agent_skills_user_home().resolve().is_relative_to(real))


if __name__ == "__main__":
    unittest.main()
