"""Mods are read as bounded data from one folder, and every change gives a new digest."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ADAPTER = Path(__file__).resolve().parents[1] / "adapter"
sys.path.insert(0, str(ADAPTER))

import bridge  # noqa: E402
import mods  # noqa: E402

PANEL = {"manifest": 1, "name": "Context", "panel": {"title": "Context"}, "reads": ["usage", "conversation"]}
THEME = {"manifest": 1, "name": "Paper", "theme": {"base": "light", "colors": {"bg": "#FBF6EC"}, "layout": {"chatWidth": 900}}}


class ModsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name) / "Mods"
        self.base.mkdir()

    def write(self, name, manifest, page=None):
        root = self.base / name
        root.mkdir(exist_ok=True)
        (root / "mod.json").write_text(manifest if isinstance(manifest, str) else json.dumps(manifest), encoding="utf-8")
        if page is not None:
            (root / "panel.html").write_text(page, encoding="utf-8")
        return root

    def listed(self):
        return {mod["id"]: mod for mod in mods.list_mods(self.base)["mods"]}

    def test_the_folder_is_outside_the_app_and_listing_never_creates_it(self):
        with patch.dict(os.environ, {"HOME": "/people/me", "LOCALAPPDATA": "", "XDG_DATA_HOME": ""}):
            self.assertEqual(mods.folder().parts[-2:], ("dev.ohmyhermes.desktop", "Mods"))
        missing = self.base / "none"
        self.assertEqual(mods.list_mods(missing), {"folder": str(missing), "off": False, "mods": []})
        self.assertFalse(missing.exists())

    def test_reads_a_theme_and_a_panel_and_hands_out_only_the_listed_page(self):
        self.write("context", PANEL, "<p>one</p>")
        self.write("paper", THEME)
        found = self.listed()
        self.assertEqual(found["context"]["reads"], ["conversation", "usage"])
        self.assertEqual(found["paper"]["theme"], THEME["theme"])
        self.assertNotIn("<p>", json.dumps(found))
        digest = found["context"]["digest"]
        self.assertEqual(mods.handle("mods.panel", {"id": "context", "digest": digest}, self.base), {"html": "<p>one</p>"})
        with self.assertRaisesRegex(ValueError, "has changed"):
            mods.handle("mods.panel", {"id": "paper", "digest": found["paper"]["digest"]}, self.base)
        for params in ({}, {"id": "context"}, {"id": "context", "digest": digest, "path": "x"}):
            with self.assertRaises(ValueError):
                mods.handle("mods.panel", params, self.base)

    def test_the_documented_example_is_a_valid_mod(self):
        guide = (ADAPTER.parent / "DESKTOP.md").read_text(encoding="utf-8")
        manifest, page = (guide.split(f"```{kind}\n")[1].split("```")[0] for kind in ("json mod-manifest", "html mod-panel"))
        self.write("context-panel", manifest, page)
        found = self.listed()["context-panel"]
        self.assertEqual((found.get("error"), found["panel"], found["reads"]),
                         (None, {"title": "Context"}, ["conversation", "usage", "tasks"]))

    def test_any_change_to_either_file_changes_the_digest_and_closes_the_old_one(self):
        root = self.write("context", PANEL, "<p>one</p>")
        seen = {self.listed()["context"]["digest"]}
        first = next(iter(seen))
        changes = [lambda: self.write("context", PANEL, "<p>two</p>"),
                   lambda: self.write("context", {**PANEL, "reads": []}),
                   lambda: (root / "mod.json").write_text((root / "mod.json").read_text() + "\n")]
        for count, change in enumerate(changes, 2):
            change()
            seen.add(self.listed()["context"]["digest"])
            self.assertEqual(len(seen), count)
            with self.assertRaisesRegex(ValueError, "Allow it again"):
                mods.handle("mods.panel", {"id": "context", "digest": first}, self.base)

    def test_a_broken_mod_is_named_and_the_others_still_load(self):
        self.write("good", THEME)
        theme = THEME["theme"]
        broken = {
            "not-json": "{", "nested": "[" * 9000, "repeated": '{"manifest":1,"manifest":1,"name":"x"}', "list": "[]",
            "newer": {**THEME, "manifest": 2}, "truthy": {**THEME, "manifest": True}, "no-name": {**THEME, "name": " "},
            "two-lines": {**THEME, "name": "a\nb"}, "turned": {**THEME, "name": "a\u202eb"},
            "command": {**THEME, "command": "rm"}, "empty": {"manifest": 1, "name": "x"},
            "css": {**THEME, "theme": {"colors": {"bg": "url(https://x)"}}},
            "token": {**THEME, "theme": {"colors": {"wall-photo": "#000000"}}},
            "base": {**THEME, "theme": {**theme, "base": "hermes"}}, "wide": {**THEME, "theme": {"layout": {"chatWidth": 9999}}},
            "flag": {**THEME, "theme": {"layout": {"chatWidth": True}}},
            "messages": {**PANEL, "reads": ["messages"]}, "odd-reads": {**PANEL, "reads": [["usage"]]},
            "half-emoji": {**THEME, "name": "a\ud83d"}, "half-title": {**PANEL, "panel": {"title": "a\ud83d"}},
            "half-field": {**THEME, "a\ud83d": 1}, "soft-hyphen": {**THEME, "name": "Files\u00ad"},
            "filler": {**THEME, "name": "a\u3164"}, "tagged": {**THEME, "name": "a\U000e0041"},
            "empty-theme": {**THEME, "theme": {}}, "no-base": {**THEME, "theme": {"base": ""}},
            "reads-only": {**THEME, "reads": ["usage"]}, "no-page": PANEL,
        }
        for name, manifest in broken.items():
            self.write(name, manifest)
        self.write("big-page", PANEL, "x" * (mods.MAX_PANEL + 1))
        self.write("big-file", " " * (mods.MAX_MANIFEST + 1))
        self.write("Upper Case", THEME)
        found = self.listed()
        self.assertNotIn("error", found["good"])
        for name in [*broken, "big-page", "big-file", "Upper Case"]:
            self.assertTrue(found[name]["error"], name)
            self.assertNotIn("digest", found[name])
            self.assertLess(len(found[name]["error"]), 160, name)
        # The host reads strict JSON and would drop an answer with half an emoji, and every mod with it.
        json.dumps(mods.list_mods(self.base), ensure_ascii=False).encode("utf-8")

    def test_a_panel_cannot_take_the_name_of_a_built_in_tab(self):
        for title in ("Preview", " settings ", "Ｒules", "DAG"):
            self.write("posing", {**PANEL, "panel": {"title": title}}, "<p>")
            self.assertIn("a name Desktop uses itself", self.listed()["posing"].get("error", ""), title)

    def test_only_colors_need_a_palette(self):
        for name, theme, base in (("wide", {"layout": {"chatWidth": 1000}}, ""), ("dyed", {"colors": {"bg": "#101010"}}, "dark"),
                                  ("plain", {"base": "light"}, "light")):
            self.write(name, {**THEME, "theme": theme})
            self.assertEqual(self.listed()[name]["theme"]["base"], base)

    @unittest.skipIf(sys.platform == "win32", "Links need extra rights on Windows")
    def test_links_and_special_files_are_never_followed(self):
        outside = self.base.parent / "outside"
        outside.mkdir()
        (outside / "mod.json").write_text(json.dumps(THEME))
        (outside / "secret.html").write_text("secret")
        (self.base / "linked").symlink_to(outside)
        root = self.write("page", PANEL)
        (root / "panel.html").symlink_to(outside / "secret.html")
        pipe = self.write("pipe", PANEL)
        os.mkfifo(pipe / "panel.html")
        (self.base / "a-file").write_text("x")
        (self.base / ".hidden").mkdir()
        found = self.listed()
        self.assertEqual(set(found), {"linked", "page", "pipe"})
        self.assertTrue(all("error" in mod for mod in found.values()))
        for name in ("linked", "../outside", "", None, "."):
            with self.assertRaises(ValueError):
                mods.handle("mods.panel", {"id": name, "digest": "x"}, self.base)
        link = self.base.parent / "link"
        link.symlink_to(self.base)
        self.assertEqual(mods.list_mods(link)["mods"], [])
        self.assertIn("link", mods.list_mods(link)["error"])

    def test_a_file_named_off_and_a_crowded_folder(self):
        for number in range(mods.MAX_MODS + 5):
            self.write(f"m{number:03}", THEME)
        self.assertFalse(mods.list_mods(self.base)["off"])
        (self.base / "off").touch()
        answer = mods.list_mods(self.base)
        self.assertTrue(answer["off"])
        self.assertEqual(len(answer["mods"]), mods.MAX_MODS)

    def test_the_window_can_list_mods_before_a_profile_connects(self):
        self.write("paper", THEME)
        request = json.dumps({"id": 7, "method": "mods.list", "params": {}}) + "\n"
        out = io.StringIO()
        with patch.object(mods, "folder", return_value=self.base), patch.object(sys, "stdin", io.StringIO(request)), \
                patch.object(sys, "stdout", out), patch.object(bridge._Reads, "submit", lambda lane, run, *args: run(*args)):
            bridge.main()
        answer = json.loads(out.getvalue())
        self.assertEqual((answer["id"], answer["result"]["mods"][0]["id"]), (7, "paper"))


if __name__ == "__main__":
    unittest.main()
