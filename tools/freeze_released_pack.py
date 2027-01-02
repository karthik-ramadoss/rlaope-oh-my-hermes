#!/usr/bin/env python3
"""Freeze the hashes of every file the v7.0.3 skill pack installed.

7.0.3 wrote reference files without recording their hashes. This table lets a
later update tell an untouched one from one a person edited, whatever happened
to the manifest or the file times since. The tag never changes, so neither
does the table; releases after it record the hashes themselves.

Usage (needs the tag, so a full clone):
    python tools/freeze_released_pack.py --check
    python tools/freeze_released_pack.py --write
"""

from __future__ import annotations

import argparse
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TAG = "v7.0.3"
TABLE = ROOT / "src" / "install" / "released_pack_7_0_3.sha256"
# Runs inside the tag's own tree, so its renderer decides what a full install holds.
INSTALL = """
import sys
from pathlib import Path
from omh.install.installer import install_skill_pack
from omh.paths import OmhPaths
home = Path(sys.argv[1])
paths = OmhPaths(omh_home=home / ".omh", hermes_home=home / ".hermes")
install_skill_pack(paths, profile="full")
print(paths.skills_dir)
"""


def render() -> str:
    archive = subprocess.run(["git", "archive", TAG], cwd=ROOT, check=True, capture_output=True).stdout
    with tempfile.TemporaryDirectory() as raw:
        tree, home = Path(raw) / "tree", Path(raw) / "home"
        (home / ".hermes").mkdir(parents=True)
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(tree, filter="data")
        env = {
            key: value for key, value in os.environ.items() if not key.startswith(("OMH_", "HERMES_"))
        } | {"HOME": str(home), "USERPROFILE": str(home), "PYTHONPATH": str(tree), "PYTHONDONTWRITEBYTECODE": "1"}
        done = subprocess.run(
            [sys.executable, "-c", INSTALL, str(home)], cwd=tree, env=env, check=True, capture_output=True, text=True
        )
        pack = Path(done.stdout.splitlines()[-1])
        rows = sorted(
            (path.relative_to(pack).as_posix(), hashlib.sha256(path.read_bytes()).hexdigest())
            for path in pack.rglob("*") if path.is_file()
        )
    return "".join(f"{digest}  {path}\n" for path, digest in rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true")
    args = parser.parse_args()
    text = render()
    if args.write:
        TABLE.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {TABLE.relative_to(ROOT)}: {len(text.splitlines())} files")
        return 0
    if not TABLE.is_file() or TABLE.read_text(encoding="utf-8") != text:
        print(f"{TABLE.relative_to(ROOT)} does not match {TAG}; run with --write", file=sys.stderr)
        return 1
    print(f"{TABLE.relative_to(ROOT)} matches {TAG}: {len(text.splitlines())} files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
