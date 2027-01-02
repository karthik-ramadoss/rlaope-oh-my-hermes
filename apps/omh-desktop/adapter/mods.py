"""Read the person's own mods from a folder outside the app. Files are data here, never code.

A mod is a folder with a small manifest and at most one page for a panel. The
window decides what to use, and only for a digest the person has allowed.
"""

from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import unicodedata

from environment import _is_link_stat, _workspaces

MAX_MANIFEST = 16 * 1024
MAX_PANEL = 512 * 1024
MAX_MODS = 40
MAX_ENTRIES = 400
READS = ("conversation", "usage", "tasks")
COLORS = ("bg", "side", "tile", "pop", "raise", "line", "ink", "body", "dim", "faint",
          "pink", "violet", "cyan", "green", "amber", "red", "brand")
LAYOUT = {"chatWidth": (620, 1400)}
METHODS = {"mods.list", "mods.panel"}
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
# Half an emoji (Cs) also cannot be sent to the window: the host drops the whole answer.
_UNSEEN = ("Cc", "Cf", "Cs", "Zl", "Zp")
_BLANK = "\u034f\u115f\u1160\u17b4\u17b5\u2800\u3164\uffa0"
# Names the window uses itself. A mod's tab must not pass for one of them.
_BUILT_IN = {"overview", "files", "artifacts", "preview", "rules", "dag", "workbench", "settings", "mods"}


def _shown(value):
    """The text without characters that hide, reorder or break it."""
    return "".join(c for c in value if unicodedata.category(c) not in _UNSEEN and c not in _BLANK)


def folder() -> Path:
    env = dict(os.environ)
    env.setdefault("HOME", str(Path.home()))
    return _workspaces(env).parent / "Mods"


def _read(path: Path, limit: int, name: str) -> bytes:
    """One plain file, not through a link, never more than the limit."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        if _is_link_stat(os.lstat(path)):
            raise ValueError(f"{name} is a link. Use a real file.")
        with open(os.open(path, flags), "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError(f"{name} is not a file.")
            data = stream.read(limit + 1)
    except FileNotFoundError:
        raise ValueError(f"{name} is missing.") from None
    except OSError:
        raise ValueError(f"{name} could not be read.") from None
    if len(data) > limit:
        raise ValueError(f"{name} is larger than {limit // 1024} KiB.")
    return data


def _only(value, keys, name):
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be an object.")
    unknown = sorted(set(value) - set(keys))
    if unknown:
        raise ValueError(f"{name} has an unknown field: {_shown(unknown[0])[:40]}.")
    return value


def _text(value, limit, name, required=True):
    if value is None and not required:
        return ""
    if not isinstance(value, str) or len(value) > limit or _shown(value) != value or (required and not value.strip()):
        raise ValueError(f"{name} must be one line of up to {limit} characters.")
    return value.strip()


def _theme(value):
    value = _only(value, ("base", "colors", "layout"), "theme")
    colors = _only(value.get("colors", {}), COLORS, "theme.colors")
    for name, color in colors.items():
        if not isinstance(color, str) or not _COLOR.fullmatch(color):
            raise ValueError(f"theme.colors.{name} must look like #1a2b3c.")
    # Only colors need a palette below them. A width alone leaves the chosen theme in place.
    base = value.get("base", "dark" if colors else "")
    if "base" in value and base not in ("dark", "light"):
        raise ValueError("theme.base must be dark or light.")
    layout = _only(value.get("layout", {}), LAYOUT, "theme.layout")
    for name, size in layout.items():
        low, high = LAYOUT[name]
        if type(size) is not int or not low <= size <= high:
            raise ValueError(f"theme.layout.{name} must be a whole number from {low} to {high}.")
    if not base and not layout:
        raise ValueError("theme is empty. Add base, colors or layout.")
    return {"base": base, "colors": colors, "layout": layout}


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("mod.json repeats a field.")
    return result


def load(root: Path):
    """The checked manifest, the panel's page and one digest over both files."""
    raw = _read(root / "mod.json", MAX_MANIFEST, "mod.json")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("mod.json is not valid JSON.") from None
    data = _only(data, ("manifest", "name", "version", "description", "theme", "panel", "reads"), "mod.json")
    if data.get("manifest") != 1 or type(data["manifest"]) is not int:
        raise ValueError("This Desktop reads mods with \"manifest\": 1.")
    result = {"name": _text(data.get("name"), 60, "name"),
              "version": _text(data.get("version"), 20, "version", False),
              "description": _text(data.get("description"), 200, "description", False),
              "theme": _theme(data["theme"]) if "theme" in data else None, "panel": None}
    reads = data.get("reads", [])
    if not isinstance(reads, list) or any(item not in READS for item in reads if isinstance(item, str)) \
            or not all(isinstance(item, str) for item in reads) or len(set(reads)) != len(reads):
        raise ValueError("reads may list " + ", ".join(READS) + ".")
    page = b""
    if "panel" in data:
        panel = _only(data["panel"], ("title",), "panel")
        title = _text(panel.get("title"), 24, "panel.title")
        if unicodedata.normalize("NFKC", title).casefold().strip() in _BUILT_IN:
            raise ValueError("panel.title is a name Desktop uses itself. Choose another one.")
        result["panel"] = {"title": title}
        page = _read(root / "panel.html", MAX_PANEL, "panel.html")
        try:
            page.decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError("panel.html must be UTF-8 text.") from None
    elif reads:
        raise ValueError("reads needs a panel.")
    if not result["theme"] and not result["panel"]:
        raise ValueError("A mod needs a theme or a panel.")
    result["reads"] = [item for item in READS if item in reads]
    digest = sha256(b"%d:" % len(raw) + raw + page).hexdigest()
    return {**result, "digest": digest}, page.decode("utf-8")


def _root(base: Path, name) -> Path:
    if not isinstance(name, str) or not _ID.fullmatch(name):
        raise ValueError("A mod folder uses lowercase letters, numbers and hyphens.")
    root = base / name
    for path in (base, root):
        try:
            found = os.lstat(path)
        except OSError:
            raise ValueError("This mod is no longer in the folder.") from None
        if _is_link_stat(found) or not stat.S_ISDIR(found.st_mode):
            raise ValueError("The mod folder is a link. Use a real folder.")
    return root


def list_mods(base: Path):
    answer = {"folder": str(base), "off": os.path.lexists(base / "off"), "mods": []}
    names = []
    try:
        if _is_link_stat(os.lstat(base)):
            return {**answer, "error": "The Mods folder is a link. Use a real folder."}
        with os.scandir(base) as entries:
            for _, entry in zip(range(MAX_ENTRIES), entries):
                if not entry.name.startswith(".") and (entry.is_dir(follow_symlinks=False) or entry.is_symlink()):
                    names.append(entry.name)
    except FileNotFoundError:
        return answer
    except OSError:
        return {**answer, "error": "The Mods folder could not be read."}
    for name in sorted(names)[:MAX_MODS]:
        try:
            answer["mods"].append({"id": name, **load(_root(base, name))[0]})
        except ValueError as exc:
            shown = _shown(name)[:60]
            answer["mods"].append({"id": shown, "name": shown, "error": str(exc)})
    return answer


def handle(method, params, base=None):
    base = Path(base) if base else folder()
    if method == "mods.list" and not params:
        return list_mods(base)
    if method == "mods.panel" and set(params) == {"id", "digest"}:
        found, page = load(_root(base, params["id"]))
        if not found["panel"] or found["digest"] != params["digest"]:
            raise ValueError("This mod has changed. Allow it again in Settings.")
        return {"html": page}
    raise ValueError("Unexpected mods parameters.")
