"""Which files of an installed skill pack OMH can show it wrote. Every other file is the person's.

The manifest records the hash of each SKILL.md, toolkit file and reference an
install wrote. A file that still has its recorded hash, or that already holds
what this release renders there, is OMH's to replace or remove. Anything else
was edited or added, or cannot be told apart from that, and is kept.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from functools import lru_cache
import os
from pathlib import Path, PurePosixPath
import re
import shutil

from ..core.errors import OmhError
from ..hashutil import sha256_file
from ..local_store import is_directory_link
from ..plugin_bundle.omh.iso_datetime import strict_fromisoformat

REFERENCE_RECORDS_KEY = "reference_files"
LOCAL_FILES_DIR_NAME = "local-skill-files"
RELEASED_PACK = Path(__file__).with_name("released_pack_7_0_3.sha256")
_SHA256 = re.compile(r"[0-9a-f]{64}")
# Written by the OS or by running a toolkit script, never by a person.
_NOT_A_PERSONS = frozenset({".DS_Store", "__pycache__"})


def reference_records(manifest: Mapping | None) -> dict[str, str]:
    """Pack-relative reference path -> the hash an install wrote there. Empty for a manifest without records."""
    return _string_records(manifest, REFERENCE_RECORDS_KEY)


def _string_records(manifest: Mapping | None, key: str) -> dict[str, str]:
    records = (manifest or {}).get(key)
    return {
        rel: digest
        for rel, digest in (records.items() if isinstance(records, dict) else ())
        if isinstance(rel, str) and isinstance(digest, str)
        and not PurePosixPath(rel).is_absolute() and ".." not in PurePosixPath(rel).parts
    }


@lru_cache(maxsize=1)
def released_hashes() -> Mapping[str, str]:
    """Pack path to hash for every file 7.0.3 installed, from `tools/freeze_released_pack.py`.

    7.0.3 is the last release that recorded no reference hashes. An older
    install is covered where its text was the same, and otherwise only while
    `_untouched_since_install` can still tell; past that its file is kept.
    """
    try:
        rows = [line.partition("  ") for line in RELEASED_PACK.read_text(encoding="utf-8").splitlines()]
    except (OSError, UnicodeError) as exc:
        raise OmhError(f"OMH's own file {RELEASED_PACK} cannot be read: {exc}; reinstall OMH, then rerun") from exc
    if not rows or not all(_SHA256.fullmatch(digest) and path for digest, _, path in rows):
        raise OmhError(f"OMH's own file {RELEASED_PACK} is damaged; reinstall OMH, then rerun")
    return {path: digest for digest, _, path in rows}


class PackOwnership:
    """Judges the files of one pack by the manifest that describes it.

    `rendered` maps the directory name a skill sits in to what this release
    renders for it: skill-relative path -> hash.
    """

    def __init__(
        self, manifest: Mapping | None, skills_dir: Path, rendered: Mapping[str, Mapping[str, str]] | None = None,
        digest_cache: dict[Path, str] | None = None,
    ) -> None:
        self.skills_dir = skills_dir
        self._rendered = rendered or {}
        self._cache = digest_cache
        # Read here, before anything is written: without it every file would pass for the person's.
        released = released_hashes()
        known = bool(manifest)
        manifest = manifest or {}
        skills = [record for record in manifest.get("skills", []) if isinstance(record, dict)]
        # Only a render mark says OMH wrote a SKILL.md: an install records every one it finds. A manifest from
        # before marks recorded a person's own skill the same way, so there only a catalog skill's hash counts.
        marked = bool(manifest.get("render_marks"))
        self._recorded = {
            str(r.get("path")): str(r.get("rendered_sha256" if marked else "sha256"))
            for r in skills
            if (r.get("rendered_sha256") if marked else PurePosixPath(str(r.get("path"))).parent.name in self._rendered)
        }
        # The bytes alone do not say who put them there: with a manifest, only in a folder it says OMH rendered.
        folders = {PurePosixPath(path).parent.as_posix() for path in self._recorded}
        self._released = {
            rel: digest for rel, digest in released.items()
            if not known or any(parent.as_posix() in folders for parent in PurePosixPath(rel).parents)
        }
        self._recorded |= _string_records(manifest, "support_files") | reference_records(manifest)
        self._installed_at, self._last_rendered = _render_time(manifest, skills)

    def wrote(self, rel: str) -> bool:
        """Whether OMH can show that the file at `rel` holds only what it wrote."""
        path = self.skills_dir / rel
        try:
            if path.is_symlink() or not path.is_file() or behind_a_link(self.skills_dir, rel):
                return False
            digest = self._digest(path)
            if digest == self._recorded.get(rel):
                return True
            if rel not in self._recorded and digest == self._released.get(rel):
                return True
            directory, current = self._render_of(rel)
            if current is None:
                return False
            return digest == current or (rel not in self._recorded and self._untouched_since_install(path, directory))
        except OSError:
            return False

    def local_files(self, directory: str = "") -> list[str]:
        """Pack-relative paths under `directory` that OMH cannot show it wrote, links included and never followed."""
        found: list[str] = []
        unreadable: list[OSError] = []
        root = self.skills_dir / directory
        for folder, folders, files in os.walk(root, onerror=unreadable.append):
            links = [name for name in folders if (Path(folder) / name).is_symlink()]
            folders[:] = sorted(name for name in folders if name not in links and name not in _NOT_A_PERSONS)
            for name in sorted([*files, *links]):
                rel = (Path(folder) / name).relative_to(self.skills_dir).as_posix()
                if name not in _NOT_A_PERSONS and not self.wrote(rel):
                    found.append(rel)
        # A folder that cannot be listed may hold anything, so it is named itself.
        found.extend(
            Path(str(error.filename)).relative_to(self.skills_dir).as_posix()
            for error in unreadable if not isinstance(error, FileNotFoundError)
        )
        return found

    def _digest(self, path: Path) -> str:
        digest = self._cache.get(path) if self._cache is not None else None
        if digest is None:
            digest = sha256_file(path)
            if self._cache is not None:
                self._cache[path] = digest
        return digest

    def _render_of(self, rel: str) -> tuple[str, str | None]:
        parts = PurePosixPath(rel).parts
        # `<category>/<label>/...` first: one name can be both a category and a skill's own directory.
        for depth in (1, 0):
            if depth < len(parts) and parts[depth] in self._rendered:
                inside = "/".join(parts[depth + 1:])
                return "/".join(parts[: depth + 1]), self._rendered[parts[depth]].get(inside)
        return "", None

    def _untouched_since_install(self, path: Path, directory: str) -> bool:
        """For a reference from before references were recorded.

        Every install wrote the references of each skill it rendered, so one
        not touched since that install still holds what it wrote. Both times
        are read because Windows reports creation, not change, as `st_ctime`.
        """
        if self._installed_at is None or directory not in self._last_rendered:
            return False
        status = path.stat()
        return max(status.st_mtime, status.st_ctime) < self._installed_at + 1


def _render_time(manifest: Mapping, skills: list[dict]) -> tuple[float | None, frozenset[str]]:
    """When the last install ran and the skill directories it rendered, or None when that proves nothing."""
    if REFERENCE_RECORDS_KEY in manifest or "reconciled_skills" in manifest or manifest.get("source") != "builtin":
        return None, frozenset()
    try:
        installed_at = strict_fromisoformat(str(manifest.get("installed_at"))).timestamp()
    except ValueError:
        return None, frozenset()
    left = {item.get("path") for item in manifest.get("prune_skipped_skills", []) if isinstance(item, dict)}
    retained = set(manifest.get("flat_layout_skills_retained", []))
    return installed_at, frozenset(
        PurePosixPath(str(record.get("path"))).parent.as_posix()
        for record in skills
        if "hermes_edit" not in record and record.get("path") not in left and record.get("name") not in retained
    )


def behind_a_link(skills_dir: Path, rel: str) -> bool:
    """Whether a folder between the pack and `rel` is a link, so the file is somewhere OMH does not manage."""
    parent = (skills_dir / rel).parent
    while parent != skills_dir and skills_dir in parent.parents:
        if is_directory_link(parent):
            return True
        parent = parent.parent
    return False


def remove_empty_parents(path: Path, stop: Path) -> None:
    """Drop the directories a removed file leaves empty, up to but not including `stop`."""
    parent = path.parent
    while parent != stop and stop in parent.parents and parent.is_dir() and not any(parent.iterdir()):
        parent.rmdir()
        parent = parent.parent


def copy_local_files(skills_dir: Path, files: Iterable[str], omh_home: Path) -> Path | None:
    """Copy a superseded pack's local files under the OMH home, where no update removes them.

    A staged update renders into a new generation, and a later one deletes the
    old generation whole. Returns the directory, or None when there was nothing
    to copy. Nothing already there is overwritten. A failed copy stops the
    update, because going on is what would lose the file.
    """
    wanted = sorted(files)
    if not wanted:
        return None
    # Named after the generation, or "omh" for a pack in `~/.omh` itself: never a hidden folder.
    base = omh_home / LOCAL_FILES_DIR_NAME / (skills_dir.parent.name.lstrip(".") or "omh")
    target, attempt = base, 1
    while any(_differs(skills_dir / rel, target / rel) for rel in wanted):
        attempt += 1
        target = base.with_name(f"{base.name}-{attempt}")
    for rel in wanted:
        source, destination = skills_dir / rel, target / rel
        if os.path.lexists(destination):
            continue
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination, follow_symlinks=False)
        except OSError as exc:
            raise OmhError(f"could not keep a copy of your file {source}: {exc}; move it aside, then rerun") from exc
    return target


def _differs(source: Path, destination: Path) -> bool:
    if not os.path.lexists(destination):
        return False
    if source.is_symlink() or destination.is_symlink():
        return not (source.is_symlink() and destination.is_symlink() and os.readlink(source) == os.readlink(destination))
    return not destination.is_file() or sha256_file(source) != sha256_file(destination)
