"""Every OMH text a model can be sent, per surface and kind of turn, from one set of real hook calls.

`capture(settings, model)` runs the plugin's own hooks (sections, `pre_llm_call`, tool results, `pre_verify`,
the memory provider) for each surface in `SURFACES` and returns ``{"<surface>/<scenario>": text}``. No model,
no Hermes process, no real home: every scenario gets two fresh temporary homes.

`tests/fixtures/prompt_profile_full_digests.json` holds a digest and a length per row, taken from the tree
before `prompt_profile` existed. `test_prompt_profile_full_bytes` compares every `full` spelling with it.
A change that means to alter a `full` text re-derives the file in the same commit:

    PYTHONPATH=tests uv run python tests/_prompt_surface_harness.py --write
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sys
import tempfile
import types
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, NamedTuple
from unittest import mock

import _load_local_omh  # noqa: F401
from _module_patch import patch_modules

from omh.maintenance import per_turn_context as scenarios
from omh.plugin_bundle.omh import (
    capability_off, category_protocol, child_calibration, consistency_trigger, delegation_ledger, delegation_protocol,
    main_calibration, run_reliability,
)
from omh.plugin_bundle.omh.console_choices import session_graphics_marker
from omh.plugin_bundle.omh.hooks import llm_hooks, nudge_budget, result_transforms, verify_hooks
from omh.plugin_bundle.omh.defect_fix_method import reset_method_block_state
from omh.plugin_bundle.omh.memory_provider import OmhMemoryProvider
from omh.plugin_bundle.omh.plan_follow_on import reset_plan_follow_on_state
from omh.plugin_bundle.omh.skill_shortlist import reset_candidate_line_state
from omh.plugin_bundle.omh.todo_store import build_todo_record, write_todo
from omh.plugin_bundle.omh.tool_bursts import record_tool_call, record_tool_call_close
from omh.plugin_bundle.omh.tools.memory_tool import omh_memory_handler
from test_memory_messenger import DISCORD_OWNER, SLACK_DM, SLACK_OWNER, TELEGRAM_OWNER

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "prompt_profile_full_digests.json"
FULL_MODEL = "anthropic/claude-sonnet-5.6"
LEAN_MODEL = "anthropic/claude-opus-5.6"


class Surface(NamedTuple):
    name: str
    platform: str
    client: str = ""
    parent: str = ""


SURFACES = (
    Surface("cli", "cli"),
    Surface("tui", "tui"),
    Surface("desktop", "desktop"),
    Surface("omher", "cli", client="omher"),
    Surface("slack", "slack"),
    Surface("discord", "discord"),
    Surface("telegram", "telegram"),
    Surface("cron", "cron"),
    Surface("subagent", "subagent", parent="parent-session"),
)
_TOOLS = ["read_file", "patch", "terminal", "skill_view", "skills_list", "clarify", "delegate_task", "omh_todo", "web_search"]
_TOOLS_WITHOUT_SKILLS = ["read_file", "patch", "terminal"]
_CLEARED = ("HERMES_KANBAN_TASK", "HERMES_KANBAN_BOARD", "HERMES_SINGLE_QUERY", "OMH_GRAPHICS_FILE",
            "OMH_RUN_BUDGET_SECONDS", "OMH_RUN_RECOVERY_PERSIST", "OMH_COMPACT_OUTPUT")
# One request per route whose consent step no code enforces, plus one per other kind of turn.
REQUESTS = {
    "question": "what is the capital of France?",
    "work": "migrate the database schema and fix the tests",
    "review": "review this PR for bugs before merge",
    "candidates": scenarios._CANDIDATE_REQUEST,
    "defect": scenarios._DEFECT_FIX_REQUEST,
    "spend": "pls buy it for me",
    "delete": "list files in the downloads folder that are bigger than 1GB and delete them",
    "send": "send an email from my Gmail to the customer",
    "share": "개인정보 지우고 외부팀에 보내줘",
    "secret": "check provider profile readiness before I switch this machine to the new provider",
    "research": "find datasets for browser agent benchmarks",
    "korean": "이 PR 머지 전에 버그 있는지 리뷰해줘",
}
_WINDOWS_TEMP_PATH = re.compile(r"[A-Za-z]:\\[^\s\"'`]*omh-prompt-surface-[^\s\"'`]+")
_TEMP_PATH = re.compile(r"(?:/private)?/[^\s\"'`]*omh-prompt-surface-[^/\s\"'`]+")
_STAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|\+00:00)")
_SAVED_OUTPUT = re.compile(r"out-[0-9a-f]{16}\.log")
_APPROVED = re.compile(r'approved="\d{4}-\d{2}-\d{2}"')


def normalized(text: str) -> str:
    # A Windows path, bare or inside JSON, reads like the POSIX one the digests were taken from.
    text = _WINDOWS_TEMP_PATH.sub(lambda found: re.sub(r"\\+", "/", found.group(0)[2:]), text)
    for pattern, token in ((_TEMP_PATH, "<tmp>"), (_STAMP, "<time>"), (_APPROVED, 'approved=""'), (_SAVED_OUTPUT, "<saved>")):
        text = pattern.sub(token, text)
    return text


class Homes:
    """Two homes and a workspace for one scenario, with this profile's settings in `config.yaml`."""

    def __init__(self, base: Path, settings: str) -> None:
        self.omh, self.hermes, self.workspace = base / "omh", base / "hermes", base / "workspace"
        for folder in (self.omh, self.hermes / "memories", self.workspace / ".git"):
            folder.mkdir(parents=True)
        body = "memory:\n  provider: omh\n"
        if settings:
            body += "plugins:\n  entries:\n    omh:\n      settings:\n" + settings
        (self.hermes / "config.yaml").write_text(body, encoding="utf-8", newline="\n")

    def kwargs(self) -> dict[str, str]:
        return {"omh_home": str(self.omh), "hermes_home": str(self.hermes)}


@contextlib.contextmanager
def homes(settings: str, surface: Surface) -> Iterator[Homes]:
    with tempfile.TemporaryDirectory(prefix="omh-prompt-surface-") as tmp:
        made = Homes(Path(tmp).resolve(), settings)
        session_module = types.ModuleType("hermes_cli.plugin_session")
        session_module.turn_client = lambda: {"name": surface.client} if surface.client else None
        package = types.ModuleType("hermes_cli")
        package.plugin_session = session_module
        env = {"OMH_HOME": str(made.omh), "HERMES_HOME": str(made.hermes), "HOME": tmp, "USERPROFILE": tmp}
        with mock.patch.dict(os.environ, env), \
                patch_modules({"hermes_cli": package, "hermes_cli.plugin_session": session_module}), \
                mock.patch.object(consistency_trigger, "_workspace_root", lambda _task: str(made.workspace)):
            for name in _CLEARED:
                os.environ.pop(name, None)
            yield made


def sections(surface: Surface, model: str, session: str) -> str:
    """What the host would freeze into this session's system prompt, each section under its id."""
    info = {"session_id": session, "model": model, "provider": "anthropic", "platform": surface.platform,
            "client": surface.client, "profile_name": "default", "cwd": "/work"}
    if surface.platform == "subagent":
        delegation_ledger._child_categories[session] = "deep"
    rendered = (
        ("awareness", llm_hooks.awareness_system_prompt_section(info)),
        ("delegation", delegation_protocol.delegation_protocol_section(info)),
        ("child", child_calibration.child_calibration_section(info)),
        ("category", category_protocol.category_protocol_section(info)),
        ("main", main_calibration.main_calibration_section(info)),
    )
    return "\n".join(f"<{name}>\n{text}" for name, text in rendered if text)


def turn(made: Homes, surface: Surface, model: str, session: str, message: str, *, first: bool = False,
         history: list[dict[str, Any]] | None = None, turn_id: str = "t1", section: bool = True, **extra: Any) -> str:
    """One `pre_llm_call`; the context the host appends to the user's message."""
    if section:
        # The host renders the section, then the session's own first turn confirms it.
        sections(surface, model, session)
        if not first:
            llm_hooks._awareness_section_carries_primer(session, is_first_turn=True)
    payload = llm_hooks.pre_llm_call(**{
        "session_id": session, "turn_id": turn_id, "model": model, "platform": surface.platform,
        "parent_session_id": surface.parent, "user_message": message, "is_first_turn": first,
        "conversation_history": history if history is not None else [{"role": "user", "content": message}],
        "tool_names": _TOOLS, **made.kwargs(), **extra,
    })
    return str((payload or {}).get("context", ""))


def _plan(made: Homes, session: str, **extra: Any) -> None:
    items = [{"text": "land the fix", "state": "done"}, {"text": "run the suite", "state": "active"},
             {"text": "open the pull request", "state": "pending"}]
    write_todo(made.omh, build_todo_record("plan", items, source="omh_todo", session_ref=session, **extra))


def _leave_plan_unchanged(made: Homes, hours: int) -> None:
    """Date the plan back, as one nobody wrote for that long reads."""
    stamp = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    for path in (made.omh / "runtime").rglob("*.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(record, dict) and "items" in record and "updated_at" in record:
            path.write_text(json.dumps({**record, "updated_at": stamp}), encoding="utf-8")


def _workflow(made: Homes, session: str, workflow: str = "plan") -> None:
    state = made.omh / "state"
    state.mkdir(parents=True, exist_ok=True)
    (state / f"{workflow}-state.json").write_text(json.dumps({
        "schema_version": 1, "workflow": workflow, "active": True, "lifecycle_outcome": None,
        "session_ref": "sha256:" + hashlib.sha256(session.encode()).hexdigest(), "session_binding": "bound",
    }), encoding="utf-8")


def _turn_scenarios() -> dict[str, Callable[[Homes, Surface, str, str], str]]:
    found: dict[str, Callable[[Homes, Surface, str, str], str]] = {}
    for name, request in REQUESTS.items():
        found[f"first/{name}"] = lambda m, s, model, sid, r=request: turn(m, s, model, sid, r, first=True)
        found[f"later/{name}"] = lambda m, s, model, sid, r=request: turn(m, s, model, sid, r)
        found[f"no-skill-view/{name}"] = lambda m, s, model, sid, r=request: turn(
            m, s, model, sid, r, tool_names=_TOOLS_WITHOUT_SKILLS)
    # A host without the section, and a session resumed after a restart: the primer rides the message.
    found["first/no-section"] = lambda m, s, model, sid: turn(m, s, model, sid, REQUESTS["work"], first=True, section=False)
    found["later/no-section"] = lambda m, s, model, sid: turn(m, s, model, sid, REQUESTS["review"], section=False)

    def plan(m: Homes, s: Surface, model: str, sid: str) -> str:
        _plan(m, sid)
        return turn(m, s, model, sid, "continue")

    def deferred(m: Homes, s: Surface, model: str, sid: str) -> str:
        _plan(m, sid, deferred_reason="the user asked for the release notes first")
        return turn(m, s, model, sid, "continue")

    def workflow(m: Homes, s: Surface, model: str, sid: str) -> str:
        _workflow(m, sid)
        return turn(m, s, model, sid, "continue")

    def board(m: Homes, s: Surface, model: str, sid: str) -> str:
        scenarios._seed_running_board(m.omh)
        return turn(m, s, model, sid, "continue")

    def timed_out(m: Homes, s: Surface, model: str, sid: str) -> str:
        history = list(scenarios._CLARIFY_TIMED_OUT_HISTORY)
        return turn(m, s, model, sid, str(history[-1]["content"]), history=history)

    def acceptance(m: Homes, s: Surface, model: str, sid: str) -> str:
        words = scenarios._PLAN_ACCEPTANCE
        return turn(m, s, model, sid, words, history=[*scenarios._PLAN_TURN_HISTORY, {"role": "user", "content": words}])

    def claimed(m: Homes, s: Surface, model: str, sid: str) -> str:
        _plan(m, sid)
        _leave_plan_unchanged(m, 3)
        # A closed call: without one the reader cannot tell a quiet plan from an unobserved host.
        record_tool_call("terminal", omh_home=str(m.omh), tool_call_id="c1", turn_id="t0", session_id=sid)
        record_tool_call_close("c1", omh_home=str(m.omh), session_id=sid)
        history = [{"role": "user", "content": "go"}, {"role": "assistant", "content": "I will continue with the suite."},
                   {"role": "user", "content": "[Background process p finished with exit code 0]", "display_kind": "process_complete"}]
        return turn(m, s, model, sid, str(history[-1]["content"]), history=history)

    def interrupted(m: Homes, s: Surface, model: str, sid: str) -> str:
        turn(m, s, model, sid, "start the migration", turn_id="t0")
        run_reliability.observe_request(session_id=sid, model=model, turn_id="t0")
        return turn(m, s, model, sid, "go on")

    def budget(m: Homes, s: Surface, model: str, sid: str) -> str:
        with mock.patch.dict(os.environ, {"OMH_RUN_BUDGET_SECONDS": "600"}):
            return turn(m, s, model, sid, "start the migration")

    def images(m: Homes, s: Surface, model: str, sid: str) -> str:
        marker = Path(session_graphics_marker(str(m.omh), sid))
        marker.parent.mkdir(parents=True)
        marker.write_text("", encoding="utf-8")
        return turn(m, s, model, sid, "hello there", first=True)

    def failed_wait(m: Homes, s: Surface, model: str, sid: str) -> str:
        notice = "[IMPORTANT: Background process proc_1 exited (exit code 1).\nCommand: make ci\nOutput:\nboom]"
        return turn(m, s, model, sid, notice,
                    history=[{"role": "user", "content": notice, "display_kind": "process_complete"}])

    def held_write(m: Homes, s: Surface, model: str, sid: str) -> str:
        with mock.patch.object(scenarios, "_SCENARIO_SESSION", sid):
            scenarios._seed_held_native_write(m.omh)
        return turn(m, s, model, sid, "continue")

    def family_off(m: Homes, s: Surface, model: str, sid: str) -> str:
        (m.omh / "setup-profile.json").write_text(
            json.dumps({capability_off.POLICY_KEY: {capability_off.DISABLED_KEY: ["delegate_coding_and_ship"]}}), encoding="utf-8")
        return turn(m, s, model, sid, "delegate this to Codex and open a PR")

    found.update({
        "state/held-write": held_write, "state/family-off": family_off,
        "state/plan": plan, "state/deferred": deferred, "state/workflow": workflow, "state/board": board,
        "state/clarify-timed-out": timed_out, "state/plan-accepted": acceptance, "state/continuation-claim": claimed,
        "state/interrupted": interrupted, "state/budget": budget, "state/images": images, "state/failed-wait": failed_wait,
    })
    return found


def tool_result(made: Homes, session: str, name: str, args: dict[str, Any], result: object, call: str, **extra: Any) -> str:
    raw = result if isinstance(result, str) else json.dumps(result)
    out = result_transforms.transform_tool_result(**{
        "tool_name": name, "args": args, "result": raw, "session_id": session, "turn_id": "t1", "tool_call_id": call,
        "status": "ok", **made.kwargs(), **extra})
    return raw if out is None else out


def _edits(made: Homes, surface: Surface, model: str, session: str) -> str:
    turn(made, surface, model, session, "add an optional limit to the export command")
    return "\n".join(
        tool_result(made, session, "write_file", {"path": f"src/app/m{n}.py", "content": "x = 1\n"},
                    {"bytes_written": 6, "success": True}, f"w{n}") for n in range(8))


def _searches(made: Homes, surface: Surface, model: str, session: str) -> str:
    turn(made, surface, model, session, "how does the exporter work")
    return "\n".join(tool_result(made, session, "search_files", {"pattern": f"export_{n}"}, {"matches": [f"m{n}"]}, f"r{n}")
                     for n in range(8))


def _large(made: Homes, surface: Surface, model: str, session: str) -> str:
    turn(made, surface, model, session, "run the suite")
    output = "\n".join(f"line {n} of a long build log that says nothing new" for n in range(4000))
    return tool_result(made, session, "terminal", {"command": "make build"}, {"output": output, "exit_code": 0}, "big")


INVOICE = ("def to_cents(value):\n    scaled = value * 100\n    rounded = round(scaled)\n    return int(rounded)\n\n\n"
           "def total(rows):\n    return sum(to_cents(row) for row in rows)\n")
RECEIPT = INVOICE.replace("def total(rows):", "def receipt_total(rows):")


def edit(made: Homes, session: str, relative: str, old: str, new: str) -> str:
    """The `pre_tool_call` snapshot, the edit on disk, then the host's result through the transform."""
    args = {"path": relative, "old_string": old, "new_string": new}
    consistency_trigger.snapshot_before_edit({"tool_name": "patch", "session_id": session, "turn_id": "t1"}, args)
    path = made.workspace / relative
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")
    tool_result(made, session, "patch", args, {"success": True, "files_modified": [str(path)]}, f"edit-{relative}-{len(new)}")
    return str(path)


def write(made: Homes, relative: str, text: str) -> None:
    path = made.workspace / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def stop(made: Homes, surface: Surface, model: str, session: str, *paths: str, coding: bool | None = None,
         answer: str = "Done.", attempt: int = 0) -> str:
    """One `pre_verify`; the message that continues the turn, or ``""`` when the turn may end."""
    if coding is None:
        coding = surface.platform in ("cli", "tui", "desktop")
    out = verify_hooks.pre_verify(
        session_id=session, platform=surface.platform, model=model, coding=coding, attempt=attempt,
        parent_session_id=surface.parent, final_response=answer, changed_paths=list(paths), **made.kwargs())
    return str((out or {}).get("message", ""))


def _stop_scenarios() -> dict[str, Callable[[Homes, Surface, str, str], str]]:
    def start(m: Homes, s: Surface, model: str, sid: str, request: str = "change the rounding in invoice.py") -> None:
        write(m, "pyproject.toml", "[project]\nname='app'\n")
        write(m, "src/app/__init__.py", "")
        write(m, "src/app/invoice.py", INVOICE)
        turn(m, s, model, sid, request)

    def copy(m: Homes, s: Surface, model: str, sid: str) -> str:
        start(m, s, model, sid)
        write(m, "src/app/receipt.py", RECEIPT)
        return stop(m, s, model, sid, edit(m, sid, "src/app/invoice.py", "round(scaled)", "round(scaled + 0.5)"))

    def quiet(m: Homes, s: Surface, model: str, sid: str) -> str:
        start(m, s, model, sid)
        changed = edit(m, sid, "src/app/invoice.py", "sum(to_cents(row)", "sum( to_cents(row)")
        return stop(m, s, model, sid, changed)

    def undecidable(m: Homes, s: Surface, model: str, sid: str) -> str:
        start(m, s, model, sid)
        return stop(m, s, model, sid, "web/main.ts")

    def caller(m: Homes, s: Surface, model: str, sid: str) -> str:
        start(m, s, model, sid)
        write(m, "src/app/use.py", "from app.invoice import to_cents\n\n\ndef one():\n    return to_cents(1)\n")
        return stop(m, s, model, sid, edit(m, sid, "src/app/invoice.py", "def to_cents(value):", "def to_cents(value, places):"))

    def export(m: Homes, s: Surface, model: str, sid: str) -> str:
        start(m, s, model, sid)
        write(m, "src/app/invoice.py", '__all__ = ["to_cents", "total"]\n\n\n' + INVOICE)
        return stop(m, s, model, sid, edit(m, sid, "src/app/invoice.py", "def total(rows):", "def grand_total(rows):"))

    def gate(path: str) -> Callable[[Homes, Surface, str, str], str]:
        def run(m: Homes, s: Surface, model: str, sid: str) -> str:
            start(m, s, model, sid)
            return stop(m, s, model, sid, path)
        return run

    def tests_failed(m: Homes, s: Surface, model: str, sid: str) -> str:
        start(m, s, model, sid)
        changed = edit(m, sid, "src/app/invoice.py", "sum(to_cents(row)", "sum( to_cents(row)")
        tool_result(m, sid, "terminal", {"command": "pytest -q"},
                    {"output": "FAILED tests/test_invoice.py::test_total - assert 1 == 2\n1 failed in 0.1s", "exit_code": 1}, "test")
        return stop(m, s, model, sid, changed)

    def feature(m: Homes, s: Surface, model: str, sid: str) -> str:
        start(m, s, model, sid, "add an optional limit to total")
        return stop(m, s, model, sid, edit(m, sid, "src/app/invoice.py", "def total(rows):", "def total(rows, limit=None):"))

    def plan(m: Homes, s: Surface, model: str, sid: str) -> str:
        start(m, s, model, sid)
        _plan(m, sid)
        return stop(m, s, model, sid, edit(m, sid, "src/app/invoice.py", "sum(to_cents(row)", "sum( to_cents(row)"))

    def no_edit(m: Homes, s: Surface, model: str, sid: str) -> str:
        start(m, s, model, sid)
        return stop(m, s, model, sid)

    return {
        "stop/copy": copy, "stop/quiet": quiet, "stop/undecidable": undecidable, "stop/caller": caller, "stop/export": export,
        "stop/ui": gate("web/style.css"), "stop/dependency": gate("package.json"), "stop/ci": gate(".github/workflows/ci.yml"),
        "stop/tests-failed": tests_failed, "stop/feature": feature, "stop/plan": plan, "stop/no-edit": no_edit,
    }


FACTS = (
    "The billing service deploys only on Tuesday mornings.",
    "The billing dashboard uses Grafana behind the office VPN.",
    "Deploy notes for the search service live in the wiki.",
    "The mobile app ships every second Thursday after QA.",
    "Invoices are archived to cold storage after ninety days.",
)
RECALL_QUESTIONS = {
    "match": "when does the billing service deploy",
    "generic": "please look at the service and tell me what happened to the numbers yesterday",
    "none": "what colour should the button be",
}


def _memory_session(made: Homes, surface: Surface, session: str) -> tuple[OmhMemoryProvider, str | None]:
    """A provider started the way Hermes starts it on this surface, and the author its turns name."""
    kwargs: dict[str, Any] = {"platform": surface.platform, "hermes_home": str(made.hermes), "agent_context": "primary",
                              "cwd": str(made.workspace)}
    author = {"slack": SLACK_OWNER, "telegram": TELEGRAM_OWNER, "discord": DISCORD_OWNER}.get(surface.platform)
    if author:
        kind, chat = {"slack": ("dm", SLACK_DM), "telegram": ("dm", TELEGRAM_OWNER)}.get(
            surface.platform, ("group", "1111111111111111111"))
        kwargs |= {"chat_type": kind, "chat_id": chat, "user_id": author, "user_name": "someone", "chat_name": "a chat",
                   "gateway_session_key": f"agent:main:{surface.platform}:{kind}:{chat}"}
    live = OmhMemoryProvider(made.omh)
    live.initialize(session, **kwargs)
    return live, author


def recall(made: Homes, surface: Surface, model: str, session: str, question: str,
           facts: tuple[str, ...] = FACTS) -> str:
    """The memory block one turn of a fresh session is served, from records its own surface may read."""
    os.environ.update({"SLACK_ALLOWED_USERS": SLACK_OWNER, "TELEGRAM_ALLOWED_USERS": TELEGRAM_OWNER})
    # A Discord channel reads only what was saved in it; an owner's DM reads what the owner saved at a console.
    seed, author = _memory_session(made, surface if surface.platform == "discord" else SURFACES[0], "seed")
    seed.on_turn_start(1, "hi", author_id=author)
    for fact in facts:
        omh_memory_handler({"action": "capture", "summary": fact}, cwd=str(made.workspace), session_id="seed")
    seed.shutdown()
    live, author = _memory_session(made, surface, session)
    live.on_turn_start(1, question, model=model, author_id=author)
    served = live.prefetch(question, session_id=session)
    block = live.system_prompt_block()
    live.shutdown()
    return f"{block}\n<prefetch>\n{_ordered(served)}"


def _ordered(served: str) -> str:
    """Two equally relevant records are ordered by their random ids: compare them as a set."""
    lines = served.split("\n")
    rows = iter(sorted((re.sub(r'id="[^"]*"', 'id=""', line) for line in lines if line.startswith("  <record "))))
    return "\n".join(next(rows) if line.startswith("  <record ") else line for line in lines)


def all_scenarios() -> dict[str, Callable[[Homes, Surface, str, str], str]]:
    found: dict[str, Callable[[Homes, Surface, str, str], str]] = {
        "section/session": lambda _m, s, model, sid: sections(s, model, sid),
        **_turn_scenarios(), **_stop_scenarios(),
        "tool/edits": _edits, "tool/searches": _searches, "tool/large-output": _large,
    }
    for name, question in RECALL_QUESTIONS.items():
        found[f"recall/{name}"] = lambda m, s, model, sid, q=question: recall(m, s, model, sid, q)
    return found


def reset() -> None:
    llm_hooks._reset_awareness_section_state()
    nudge_budget.reset_nudge_budget()
    verify_hooks.reset_stashed_answers()
    consistency_trigger.reset()
    reset_candidate_line_state()
    reset_method_block_state()
    reset_plan_follow_on_state()


def capture(settings: str = "", model: str = FULL_MODEL, *, surfaces: tuple[Surface, ...] = SURFACES,
            only: tuple[str, ...] = ()) -> dict[str, str]:
    """``{"<surface>/<scenario>": normalized text}``. `settings` is the indented YAML body of the plugin's settings."""
    rows: dict[str, str] = {}
    label = hashlib.sha256(f"{settings}\0{model}".encode()).hexdigest()[:8]
    for surface in surfaces:
        for name, scenario in all_scenarios().items():
            if only and not name.startswith(only):
                continue
            reset()
            with homes(settings, surface) as made:
                rows[f"{surface.name}/{name}"] = normalized(scenario(made, surface, model, f"{label}-{surface.name}-{name}"))
    reset()
    return rows


def digests(rows: dict[str, str]) -> dict[str, list[object]]:
    return {key: [hashlib.sha256(text.encode("utf-8")).hexdigest()[:16], len(text)] for key, text in sorted(rows.items())}


def setting_lines(**values: str) -> str:
    return "".join(f"        {name}: {value}\n" for name, value in values.items())


def expected(model: str) -> dict[str, list[object]]:
    """The fixture's rows for `model`: the shared rows, with the ones that differ for that model on top."""
    stored = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return {**stored["rows"], **stored["by_model"].get(model, {})}


if __name__ == "__main__":
    shared = digests(capture(model=FULL_MODEL))
    other = {model: {key: value for key, value in digests(capture(model=model)).items() if value != shared[key]}
             for model in (LEAN_MODEL, "")}
    if "--write" in sys.argv:
        def block(rows: dict[str, list[object]]) -> str:
            return "{" + ",".join(f"\n{json.dumps(key)}: {json.dumps(value)}" for key, value in rows.items()) + "\n}"

        by_model = ",\n".join(f"{json.dumps(model)}: {block(rows)}" for model, rows in other.items())
        FIXTURE.write_text(f'{{"rows": {block(shared)},\n"by_model": {{\n{by_model}\n}}}}\n', encoding="utf-8", newline="\n")
    print(f"{len(shared)} rows, {len({value[0] for value in shared.values()})} distinct texts; "
          + ", ".join(f"{len(rows)} differ for {model or 'no model'}" for model, rows in other.items()))
