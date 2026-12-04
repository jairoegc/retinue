# ----------------------------------------------------------------------------
#  FILE     guard_state_owners.py
#  PURPOSE  PreToolUse hook: only a state file's declared owner may write it.
#  PART OF  retinue
#  CREATED  2026-10-16
# ----------------------------------------------------------------------------
#  READ     Owners live in the policy's `state` (retinue copies the roster's
#           `state_files`). The writer is the policy agent whose folder
#           contains CLAUDE_PROJECT_DIR.
#  GOTCHA   Bash writes into the state folder are denied for everyone,
#           owners included: a shell command can't be attributed to one file
#           reliably. Owners use Write/Edit. Only writes that *reach* the
#           folder count; where the shell hides the target (cd, a variable,
#           xargs, find -delete) the guard assumes the worst. The folder is
#           the policy's `state.folder` (the engine's state folder once the
#           instance's state moved there), named absolutely or from home
#           (~/, $HOME/); the old in-instance folder name always counts.
#  GOTCHA   No policy: no state folder, so file writes pass. A stale policy
#           denies state writes only; one that doesn't parse denies file
#           writes (run_guard).
# ----------------------------------------------------------------------------

import json
import os
import re
from pathlib import Path

from common import (
    CHANGES_DIR,
    FILE_TOOLS,
    HIDDEN_TARGET,
    MUTATING,
    REDIRECT_TARGET,
    SEGMENTS,
    PolicyError,
    command_of,
    display_names,
    file_targets,
    load_policy,
    run_guard,
)

# The old in-instance state folder's name: still caught after the move.
STATE_DIR = "shared-context"


def state_names(found=None) -> tuple:
    """The words that name the state folder in a shell command.

    The old folder name, plus the policy's folder as written absolutely and
    relative to home (which `~/` and `$HOME/` spellings contain).
    """
    names = [STATE_DIR]
    folder = found.data.get("state", {}).get("folder") if found else None
    if folder:
        names.append(folder.rstrip("/"))
        home = str(Path.home()).rstrip("/") + "/"
        if folder.startswith(home) and folder != home:
            names.append(folder[len(home) :].rstrip("/"))
    return tuple(dict.fromkeys(n for n in names if n))


def names_state(words: str, names: tuple = (STATE_DIR,)) -> bool:
    # A name ends where a path word ends: `.../retinue` must not match a
    # sibling such as `.../retinue-gate`.
    return any(re.search(re.escape(name) + r"(?![\w.-])", words) for name in names)


def may_reach_state(words: str, names: tuple = (STATE_DIR,)) -> bool:
    return names_state(words, names) or "$" in words or "`" in words


def shell_writes_state(command: str, names: tuple = (STATE_DIR,)) -> bool:
    # Called only for commands that name the folder at all.
    segments = SEGMENTS.split(command)
    if any(HIDDEN_TARGET.search(segment) for segment in segments):
        return True
    for segment in segments:
        if CHANGES_DIR.search(segment) and may_reach_state(segment, names):
            return True
        if any(may_reach_state(t, names) for t in REDIRECT_TARGET.findall(segment)):
            return True
        if MUTATING.search(segment) and may_reach_state(segment, names):
            return True
    return False


def shell_policy():
    # The folder only: a stale policy still says where it is, and one that
    # doesn't parse leaves the old name, which is always checked.
    try:
        return load_policy()
    except PolicyError as exc:
        return exc.stale


def check_owner(event: dict) -> str | None:
    tool_name = event.get("tool_name", "")
    tool_input = event.get("tool_input") or {}
    gate, _ = display_names()

    if tool_name == "Bash":
        command = command_of(tool_input)
        names = state_names(shell_policy())
        if names_state(command, names) and shell_writes_state(command, names):
            return (
                f"{gate}: shell writes into the state folder are not allowed; "
                "the owner uses Write or Edit."
            )
        return None
    if tool_name not in FILE_TOOLS:
        return None

    # No policy declares no state folder: nothing is owned (spec). A stale
    # one still says where the folder is: writes elsewhere pass, writes
    # into it are denied below. A policy that doesn't parse denies all.
    problem = None
    try:
        found = load_policy()
    except PolicyError as exc:
        if exc.stale is None:
            raise
        found, problem = exc.stale, str(exc)
    cwd = Path(event.get("cwd") or ".")
    denial = notify_key_denial(tool_input, cwd, found, gate)
    if denial:
        return denial
    shared = found.state_folder() if found else None
    if shared is None:
        return None
    # A patch can name several files; the first one inside the state folder
    # decides. A call naming no file resolves to cwd, as before.
    for raw in file_targets(tool_input) or [""]:
        target = (cwd / Path(raw).expanduser()).resolve()
        if shared in target.parents:
            if problem is not None:
                return f"{gate}: state write blocked, {problem}"
            return owner_denial(target, shared, cwd, gate, found)
    return None


NOTIFY_KEY = re.compile(r"\bnotify\b")


def notify_key_denial(tool_input, cwd: Path, found, gate: str) -> str | None:
    """Deny a file-tool change to the instance's `notify` key (self-notify D6).

    The instance file is the policy source named `instance.json`. A Write is
    compared key to key; an edit or patch is denied when its text names the
    key at all, which may refuse an edit near it: the operator edits by hand.
    Script writes are not seen here, as for every file.
    """
    if found is None:
        return None
    sources = [Path(path) for path in found.data.get("sources", {})]
    instance = next((path for path in sources if path.name == "instance.json"), None)
    if instance is None:
        return None
    targets = [
        (cwd / Path(raw).expanduser()).resolve() for raw in file_targets(tool_input)
    ]
    if instance.resolve() not in targets:
        return None
    message = (
        f"{gate}: instance.json's notify key is the operator's; they edit it by hand."
    )
    if isinstance(tool_input, dict) and isinstance(tool_input.get("content"), str):
        try:
            new = json.loads(tool_input["content"]).get("notify")
            old = json.loads(instance.read_text()).get("notify")
        except (ValueError, OSError, AttributeError):
            return message
        return None if new == old else message
    return message if NOTIFY_KEY.search(json.dumps(tool_input)) else None


def owner_of(relative: str, files: dict) -> str | None:
    """The owner of a state path: its own entry, else the longest folder above it.

    A folder key (`opencode-ledger`) owns every file under it, one level or
    more (the monthly run logs), and nothing that merely starts with its name.
    """
    if relative in files:
        return files[relative]
    folders = [key for key in files if relative.startswith(key.rstrip("/") + "/")]
    return files[max(folders, key=len)] if folders else None


def owner_denial(target: Path, shared: Path, cwd: Path, gate: str, found) -> str | None:
    relative = target.relative_to(shared).as_posix()
    owner = owner_of(relative, found.state_owners())
    if owner is None:
        return f"{gate}: {relative} has no owner in the roster; declare it first."
    project_dir = Path(os.environ.get("CLAUDE_PROJECT_DIR") or cwd).resolve()
    writer = found.agent_for_dir(project_dir)
    if writer != owner:
        return f"{gate}: {relative} is owned by {owner}; {writer} may not write it."
    return None


if __name__ == "__main__":
    run_guard(check_owner)
