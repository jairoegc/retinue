# ----------------------------------------------------------------------------
#  FILE     common.py
#  PURPOSE  Shared plumbing for the gate's Claude Code hooks.
#  PART OF  retinue
#  CREATED  2026-10-16
# ----------------------------------------------------------------------------
#  READ     Hook I/O follows the Claude Code hooks contract: event JSON on
#           stdin, decision JSON on stdout, exit 0. Who is who (agents,
#           names, delegated env var, grants) comes from the policy file
#           (policy.py); the gate imports no retinue code.
#  GOTCHA   A hook that crashes is a non-blocking error: the tool call goes
#           through. run_guard() turns any crash into a deny.
#  GOTCHA   Hooks run on system python3 (3.10 here): stdlib only.
# ----------------------------------------------------------------------------

import hashlib
import json
import os
import re
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import policy
from policy import Policy, PolicyError

# --[ 1. locations and names ]------------------------------------------------
#
# The gate's own state hangs off Path.home(), so tests isolate the hooks by
# pointing HOME at a temp dir. It is not in the policy: a policy must not be
# able to move the approvals out of the secrets guard's sight.

GATE_STATE_DIR = Path.home() / ".local" / "state" / "retinue"
APPROVALS_DIR = GATE_STATE_DIR / "approvals"
# What waits on an approve: written on deny, read by the pets pulse. Shape
# only (tool, target kind, cwd, time), never the tool's input.
PENDING_DIR = GATE_STATE_DIR / "pending"
# The Teamwork Graph CLI's own read/write map, cached per binary (gate/twg.py).
# Only the gate writes it; the secrets guard keeps every agent out.
TWG_MAP_FILE = GATE_STATE_DIR / "twg-map.json"
APPROVAL_TTL_SECONDS = 600
NEUTRAL_GATE = "Gate"
NEUTRAL_ORCHESTRATOR = "the orchestrator"


def load_policy() -> "Policy | None":
    """The policy, or None when there is no policy file at all.

    Raises:
        PolicyError: the file exists but can't be used. Callers let
            run_guard turn that into a deny.
    """
    return policy.load()


def policy_or_none() -> "Policy | None":
    # Never raises: for the secrets guard and names, which must not turn a
    # broken policy into "block everything".
    try:
        return policy.load()
    except PolicyError:
        return None


def display_names() -> tuple:
    found = policy_or_none()
    if found is None:
        return NEUTRAL_GATE, NEUTRAL_ORCHESTRATOR
    names = found.names
    return names.get("gate", NEUTRAL_GATE), names.get(
        "orchestrator", NEUTRAL_ORCHESTRATOR
    )


def delegated(found: "Policy | None") -> bool:
    """True in a delegated or scheduled run: its prompt is not the operator's,
    so it can neither record nor use an approval. With no policy the marker
    is unknown, and nothing it guards is given anyway."""
    name = found.data.get("delegated_env") if found is not None else None
    return bool(name and os.environ.get(name))


# The words that say a card will answer; the plugin looks for them to add the
# typed form when no card can be shown (gate/opencode/approval_channel.ts).
CARD_MARK = "on the approval card"


def cards_on(found: "Policy | None") -> bool:
    """The policy's card switch; only a literal true turns it on. The plugin
    adds the typed form when the fence or the session says no card can show."""
    return found is not None and found.data.get("approval_cards") is True


def missing_policy() -> str:
    return f"no gate policy at {policy.policy_path()}"


# --[ 2. hook I/O ]-----------------------------------------------------------

Check = Callable[[dict], str | None]


def deny(reason: str) -> None:
    """Emit a PreToolUse deny decision on stdout."""
    decision = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }
    json.dump(decision, sys.stdout)


def run_guard(check: Check) -> None:
    """Run a PreToolUse check fail-closed: a None result allows the call.

    Args:
        check: returns a deny reason, or None to allow.
    """
    try:
        event = json.load(sys.stdin)
        reason = check(event)
    # Broad on purpose: a guard that can't decide must block, and an
    # uncaught exception would let the call through.
    except Exception as exc:  # noqa: BLE001
        gate, _ = display_names()
        deny(f"{gate} hook failed, blocking to be safe: {exc!r}")
        return
    if reason:
        deny(reason)


# --[ 3. helpers ]------------------------------------------------------------


def iter_strings(value: Any) -> Iterator[str]:
    """Yield every string leaf in a JSON-like value."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from iter_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from iter_strings(item)


# Whitespace outside every JavaScript token: a literal cannot be open at either
# end of a parsable program, so trimming these cannot change what runs.
_EDGE_WHITESPACE = " \t\n\v\f ﻿  "


def canonical_input(tool_name: str, tool_input: dict) -> dict:
    """Return the input whose hash is the draft id (design D4).

    Only a Code Mode payload (`*__execute`) is canonicalised, and only when it
    holds no carriage return: its leading and trailing whitespace is dropped.
    A payload with a CR (CRLF or lone CR) keeps its exact bytes, so its id
    does not move; merging CRLF with LF is a later change. Nothing else is
    touched, and wrapper fields never reach this function.
    """
    code = tool_input.get("code") if isinstance(tool_input, dict) else None
    if not tool_name.endswith("__execute") or not isinstance(code, str) or "\r" in code:
        return tool_input
    return {**tool_input, "code": code.strip(_EDGE_WHITESPACE)}


def draft_id(tool_name: str, tool_input: dict) -> str:
    """Return the 12-hex id that binds an approval to one exact tool call."""
    canonical = json.dumps(
        {"tool": tool_name, "input": canonical_input(tool_name, tool_input)},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()[:12]


def consume_approval(approval_id: str) -> bool:
    marker = APPROVALS_DIR / approval_id
    try:
        recorded_at = float(marker.read_text())
    except (FileNotFoundError, ValueError):
        return False
    # One shot: an approval covers one execution, even a failed one.
    marker.unlink(missing_ok=True)
    return time.time() - recorded_at <= APPROVAL_TTL_SECONDS


def record_pending(approval_id: str, tool_name: str, target: str, cwd: str) -> None:
    """Note that a draft waits for `approve <id>`: shape only, never the input.

    The pets pulse reads these to show the waiting agent and bring the gate.
    """
    try:
        PENDING_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        now = time.time()
        # Swept here, the only writer: an expired record is a stale pet.
        for old in PENDING_DIR.glob("*.json"):
            if now - old.stat().st_mtime > APPROVAL_TTL_SECONDS:
                old.unlink(missing_ok=True)
        record = {"cwd": cwd, "tool": tool_name, "target": target, "at": now}
        (PENDING_DIR / f"{approval_id}.json").write_text(json.dumps(record))
    except OSError:
        return


# --[ 4. shell write shapes ]-------------------------------------------------
#
# Best effort: what a shell command writes, read off its words. Shared by
# the state-owner and write-grants guards; both fail closed on the shapes
# that hide a target.

FILE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit", "apply_patch"}
# Copilot's apply_patch sends the whole patch as ONE STRING, not a dict. The
# files it touches are named only in these headers.
PATCH_PATH = re.compile(
    r"^\*\*\* (?:Add File|Update File|Delete File|Move to):[ \t]*(.+?)[ \t]*$",
    re.MULTILINE,
)


def file_targets(tool_input: Any) -> list[str]:
    """Return the file paths a file tool names, or [] when it names none.

    Args:
        tool_input: the event's tool_input, a dict or a raw patch string.
    """
    if isinstance(tool_input, str):
        return PATCH_PATH.findall(tool_input)
    if isinstance(tool_input, dict):
        # Claude names the file `file_path`; Copilot's CLI names it `path`.
        raw = (
            tool_input.get("file_path")
            or tool_input.get("notebook_path")
            or tool_input.get("path")
        )
        return [raw] if isinstance(raw, str) and raw else []
    return []


def command_of(tool_input: Any) -> str:
    """Return the shell command a Bash call carries.

    Args:
        tool_input: a mapping with `command` (Claude, Copilot CLI) or the bare
            command string (the VS Code agent host).

    Raises:
        TypeError: any other shape; the guard then blocks and names it.
    """
    if isinstance(tool_input, str):
        return tool_input
    if isinstance(tool_input, dict):
        return tool_input.get("command", "")
    raise TypeError(f"unreadable shell input of type {type(tool_input).__name__}")


# Simple commands of a pipeline or list; `||` before `|` on purpose.
SEGMENTS = re.compile(r"&&|\|\||[;|\n]")
# Redirect targets (not 2>&1 or >&2).
REDIRECT_TARGET = re.compile(r"(?<![0-9&<])>>?(?!&)\s*(\S+)")
MUTATING = re.compile(r"\b(tee|mv|cp|rm|truncate|touch|dd)\b|\bsed\s+-i")
# Shapes where the write's target isn't among the segment's own words.
HIDDEN_TARGET = re.compile(r"\bxargs\b|\s-(exec|delete)\b")
# A cd hides later targets only when it may land in the folder: nearly
# every command starts with `cd <repo> &&`, and that one is harmless.
CHANGES_DIR = re.compile(r"^\s*(cd|pushd)\b")
