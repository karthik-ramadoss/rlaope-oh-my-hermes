"""How much OMH text this profile's model gets: `prompt_profile`, and one switch per piece.

All of them live in the profile's own ``config.yaml`` at ``plugins.entries.omh.settings.<name>``, read fresh
like `recall_mode`, so a change applies from the next turn without restarting Hermes.

``prompt_profile`` is ``full`` (default: every byte as before this setting), ``lean``, or ``auto``: lean for
Claude Opus 5.6 and full for every other model, an unknown one included. Each switch decides one piece; unset, it
follows the profile, and written, it wins over the profile in both directions:

==================== ===================== =========== ===============================================
switch               values                in lean     piece
==================== ===================== =========== ===============================================
``round_end``        ``full`` ``facts``    ``facts``   what may continue a turn at its end
``route_skill_line`` ``full`` ``lean``     ``lean``    the skill the router decided for the request
                     ``off``
``skill_suggestions`` (`skill_shortlist`)  ``off``     skills that only rank as similar to the request
``recall_size``      ``full`` ``lean``     ``lean``    how many saved records a turn is served
``work_nudges``      ``on`` ``off``        ``off``     plan and delegation nudges
``method_notes``     ``on`` ``off``        ``off``     Debugging Method, Console Choices, how-to-test advice
``calibration``      ``on`` ``off``        ``off``     model-specific and category working advice
``output_compactor`` ``on`` ``off``        ``off``     shortening of long tool output
==================== ===================== =========== ===============================================

The wording of the session section, the child section and the turn notes follows ``prompt_profile`` alone
(`base_prompt`). What a session's system prompt froze stays; only later turns follow a model switch, so the lean
session text names no model and stays true for any.

Consent text, the PR gate, secret checks, the claim guard and memory consolidation have no switch.

An unknown value, or a config this reader cannot follow, counts as unset and is logged once.
"""
from __future__ import annotations

from collections import OrderedDict
import logging
from pathlib import Path
import re
import threading
import time
from typing import Final, NamedTuple

from . import runtime_paths
from .hermes_delegation import _projected_model_alias

PROFILE_SETTING: Final = "prompt_profile"
PROFILES: Final = ("full", "lean", "auto")
# The models `auto` gives the lean profile. One is added only after its own comparison run.
LEAN_MODELS: Final = frozenset({"claude-opus-5-6"})
# Each switch's values, the `full` one first and the lean one second.
SWITCHES: Final[dict[str, tuple[str, ...]]] = {
    "round_end": ("full", "facts"),
    "route_skill_line": ("full", "lean", "off"),
    "recall_size": ("full", "lean"),
    "work_nudges": ("on", "off"),
    "method_notes": ("on", "off"),
    "calibration": ("on", "off"),
    "output_compactor": ("on", "off"),
}
# Bare `off` and `on` are YAML booleans, and `hermes config set` stores them as `false` and `true`.
_SPELLINGS: Final = {"false": "off", "no": "off", "0": "off", "true": "on", "yes": "on", "1": "on"}
# What a host or a cloud adds around one model's name: a Bedrock region and vendor, a release date, Bedrock's version,
# the 1M-context mark. Every other addition (`-fast`, `:thinking`) is another way of running it, and stays `full`.
_MODEL_WRAPPING: Final = re.compile(
    r"(?:(?:[a-z]{2,6}\.)?anthropic\.)?(?P<name>[a-z0-9.-]+?)(?:[-@](?:\d{8}|\d{4}-\d{2}-\d{2}))?(?:-v\d+(?::\d+)?)?(?:\[1m\])?"
)
_MAX_CONFIG_BYTES: Final = 1048576
_MAX_SESSIONS: Final = 1024
# Two writes inside one tick of the file clock look the same, and `lean` is as long as `full`: a file is kept only
# once its last write is this far behind. The coarsest clock in use, FAT's, ticks every two seconds.
_SETTLED_NS: Final = 2_000_000_000
_LOG = logging.getLogger("omh.prompt_profile")


class PromptSettings(NamedTuple):
    """One turn's decisions. The defaults are the `full` profile."""

    lean: bool = False
    round_end: str = "full"
    route_skill_line: str = "full"
    recall_size: str = "full"
    work_nudges: bool = True
    method_notes: bool = True
    calibration: bool = True
    output_compactor: bool = True


FULL: Final = PromptSettings()

_lock = threading.Lock()
# The written settings of each config file, kept while its size and times stand still: the tool-result hook asks
# on every call.
_read: OrderedDict[str, tuple[tuple[int, ...], dict[str, str]]] = OrderedDict()
_models: OrderedDict[str, str] = OrderedDict()
_reported: set[tuple[str, str]] = set()


def lean_model(model: object) -> bool:
    """Whether `auto` gives this model the lean profile. A name the alias tables do not know is not one."""
    if not isinstance(model, str):
        return False
    wrapped = _MODEL_WRAPPING.fullmatch(model.strip().casefold().rsplit("/", 1)[-1])
    return bool(wrapped) and _projected_model_alias(wrapped["name"])[0] in LEAN_MODELS


def note_session_model(session_id: object, model: object) -> None:
    """Remember which model runs this session: the tool-result hook is given none."""
    if not isinstance(session_id, str) or not session_id:
        return
    with _lock:
        _models[session_id] = str(model or "")
        _models.move_to_end(session_id)
        while len(_models) > _MAX_SESSIONS:
            _models.popitem(last=False)


def prompt_settings(hermes_home: object = None, model: object = "") -> PromptSettings:
    """The decisions for a turn of `model` under this profile. Never raises; anything unreadable is `full`."""
    written = _written(hermes_home)
    if not written:
        return FULL
    profile = written.get(PROFILE_SETTING, "full")
    lean = profile == "lean" or (profile == "auto" and lean_model(model))
    chosen = {name: written.get(name, values[1] if lean else values[0]) for name, values in SWITCHES.items()}
    return PromptSettings(
        lean=lean,
        round_end=chosen["round_end"],
        route_skill_line=chosen["route_skill_line"],
        recall_size=chosen["recall_size"],
        **{name: chosen[name] == "on" for name in ("work_nudges", "method_notes", "calibration", "output_compactor")},
    )


def session_prompt_settings(hermes_home: object, session_id: object) -> PromptSettings:
    """`prompt_settings` for the model `note_session_model` last saw in this session."""
    with _lock:
        model = _models.get(session_id, "") if isinstance(session_id, str) else ""
    return prompt_settings(hermes_home, model)


def _written(hermes_home: object) -> dict[str, str]:
    """The recognized settings as written, by name; ``{}`` when none is or the file cannot be read."""
    try:
        home = Path(str(hermes_home)) if hermes_home else runtime_paths.plugin_home(None, hermes=True)
        path = home.expanduser() / "config.yaml"
        stat = path.stat()
        stamp = (stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size, stat.st_ino)
        with _lock:
            kept = _read.get(str(path))
            if kept and kept[0] == stamp:
                return kept[1]
        settled = time.time_ns() - max(stat.st_mtime_ns, stat.st_ctime_ns) > _SETTLED_NS
        found = _parse(path) if stat.st_size <= _MAX_CONFIG_BYTES else {}
    except (runtime_paths.RuntimeBindingError, OSError, RuntimeError, ValueError):
        return {}
    if not settled:
        return found
    with _lock:
        _read[str(path)] = (stamp, found)
        _read.move_to_end(str(path))
        while len(_read) > 32:
            _read.popitem(last=False)
    return found


def _parse(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    found: dict[str, str] = {}
    if not any(name in text for name in (PROFILE_SETTING, *SWITCHES)):
        return found
    for name, values in {PROFILE_SETTING: PROFILES, **SWITCHES}.items():
        raw = (runtime_paths.plugin_setting_text(text, name) or "").strip().lower()
        spelled = raw if raw in values else _SPELLINGS.get(raw, raw)
        if spelled in values:
            found[name] = spelled
        elif raw and (name, raw[:64]) not in _reported and len(_reported) < 64:
            _reported.add((name, raw[:64]))
            _LOG.warning("omh setting %s has an unknown value; using the default (%s)", name, "|".join(values))
    return found


def reset_prompt_profile_state() -> None:
    """Test seam: forget remembered sessions and read files."""
    with _lock:
        _read.clear()
        _models.clear()
        _reported.clear()


__all__ = [
    "FULL",
    "LEAN_MODELS",
    "PROFILES",
    "PROFILE_SETTING",
    "PromptSettings",
    "SWITCHES",
    "lean_model",
    "note_session_model",
    "prompt_settings",
    "reset_prompt_profile_state",
    "session_prompt_settings",
]
