"""Skills a release removed from the catalog, and where each one's work went.

One table and one lookup. It lives in the plugin bundle because the plugin may
not import the installer's package, while the installer, the CLI and the TUI may
import the plugin's (stdlib only, so it also loads where OMH is not installed).

A row is for a skill with no definition left. The skills retired earlier keep a
`retired` exposure row in `skills/catalog.py` and are not listed here.
"""
from __future__ import annotations

from typing import NamedTuple


class SkillRetirement(NamedTuple):
    name: str  # canonical catalog name, e.g. "rust"
    label: str  # the directory and `name:` it was installed under, e.g. "omh-rust"
    successor: str  # the installed label that does this work now, or "" when no skill does
    version: str  # the release that removed it


RETIREMENTS: tuple[SkillRetirement, ...] = ()


def skill_retirement(name: str) -> SkillRetirement | None:
    """The row for a retired skill, by canonical name, label, `/label` or install path; else None.

    The successor returned is the one in use today: a successor that was itself
    retired later is followed to the end.
    """
    wanted = name.strip().rstrip("/").rsplit("/", 1)[-1].casefold()
    if not wanted:
        return None
    rows = {key.casefold(): row for row in RETIREMENTS for key in (row.name, row.label)}
    found = rows.get(wanted)
    if found is None:
        return None
    successor, seen = found.successor, {found.label.casefold()}
    while successor and (later := rows.get(successor.casefold())) is not None:
        if later.label.casefold() in seen:
            return found._replace(successor="")
        seen.add(later.label.casefold())
        successor = later.successor
    return found._replace(successor=successor)


def retirement_pointer(name: str) -> str:
    """One line saying where a retired skill's work went, or "" when `name` is not a retired skill."""
    row = skill_retirement(name)
    if row is None:
        return ""
    target = f"use `{row.successor}` instead" if row.successor else "no skill replaces it, so ask for the task directly"
    return f"`{row.label}` was retired in OMH {row.version}; {target}."
