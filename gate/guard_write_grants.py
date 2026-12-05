# ----------------------------------------------------------------------------
#  FILE     guard_write_grants.py
#  PURPOSE  PreToolUse hook: a gated agent writes only in its home and grants.
#  PART OF  retinue
#  CREATED  2026-10-21
# ----------------------------------------------------------------------------
#  READ     Grants: the policy's `grants.records`. The writer is the policy
#           agent whose folder holds CLAUDE_PROJECT_DIR; the orchestrator is
#           exempt (it writes in front of the operator).
#  GOTCHA   Shell targets are read off the command's words. Writes made
#           inside an interpreter (python3 x.py, soffice --outdir) are
#           invisible here: helper scripts call grants.check_write, and the
#           sandbox is the real fence. Guard, not sandbox.
#  GOTCHA   No policy: no agent, no grant, so every session is fenced to
#           its own folder. A stale policy: only the agent's home is open.
#           A policy that doesn't parse denies (run_guard).
#  GOTCHA   A session in no roster agent's home is fenced to its own folder
#           (its git work tree, else the folder). A front-end in Full access
#           answers OpenCode's own folder ask, so this is the only fence.
# ----------------------------------------------------------------------------

import os
import shlex
import subprocess
from functools import lru_cache
from pathlib import Path

from common import (
    CARD_MARK,
    FILE_TOOLS,
    PolicyError,
    cards_on,
    command_of,
    consume_approval,
    delegated,
    display_names,
    draft_id,
    file_targets,
    load_policy,
    missing_policy,
    record_pending,
    run_guard,
)
from policy import canonical, covers

# --[ 1. shell targets ]------------------------------------------------------
#
# One tokenizer pass with shell punctuation split out, so `a>b` inside
# quotes stays text and `x>f` outside is a redirect. Unknowable targets
# ($VAR, backticks, xargs) come back as None: the caller denies.

SEPARATORS = {";", "&&", "||", "|", "&", ";;"}
REDIRECTS = {">", ">>", ">|", "&>", "&>>"}
WRAPPERS = {"sudo", "env", "command", "time", "nohup"}
WRITES_ALL_ARGS = {"tee", "rm", "truncate", "touch", "mkdir", "rmdir", "mv"}
WRITES_LAST_ARG = {"cp", "install", "ln", "rsync"}
HIDES_TARGET = {"xargs"}


def tokens(command: str) -> list | None:
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        return list(lexer)
    except ValueError:  # unbalanced quotes: can't tell what is written
        return None


def segments(words: list) -> list:
    out, current = [], []
    for word in words:
        if word in SEPARATORS:
            out.append(current)
            current = []
        else:
            current.append(word)
    out.append(current)
    return [segment for segment in out if segment]


def program_and_args(segment: list) -> tuple:
    words = [w for w in segment if w not in REDIRECTS]
    while words and (words[0] in WRAPPERS or "=" in words[0] and words[0][0] != "-"):
        words = words[1:]
    return (words[0], words[1:]) if words else ("", [])


def segment_targets(segment: list) -> list:
    targets = [
        segment[i + 1]
        for i, word in enumerate(segment[:-1])
        if word in REDIRECTS and not segment[i + 1].startswith("/dev/")
    ]
    program, args = program_and_args(segment)
    program = Path(program).name
    if "-exec" in args or "-delete" in args or program in HIDES_TARGET:
        return [None]
    operands = [arg for arg in args if not arg.startswith("-")]
    if program in WRITES_ALL_ARGS:
        targets += operands
    elif program in WRITES_LAST_ARG:
        targets += operands[-1:]
    elif program == "sed" and any(a.startswith("-i") for a in args):
        targets += operands[1:]
    elif program == "dd":
        targets += [arg[3:] for arg in args if arg.startswith("of=")]
    return targets


def shell_targets(command: str, cwd: Path) -> list | None:
    """Absolute paths a command writes, or None when one can't be known."""
    words = tokens(command)
    if words is None:
        return None
    found = []
    for segment in segments(words):
        program, args = program_and_args(segment)
        if program in ("cd", "pushd"):
            if args and ("$" in args[0] or "`" in args[0]):
                return None
            cwd = cwd / Path(args[0] if args else "~").expanduser()
            continue
        for target in segment_targets(segment):
            if target is None or "$" in target or "`" in target:
                return None
            found.append(cwd / Path(target).expanduser())
    return found


# --[ 2. own folder of a session with no roster agent ]-----------------------


@lru_cache(maxsize=32)
def own_folder(folder: Path) -> Path | None:
    """The git work tree `folder` is in, else `folder`; None for ~ and /.

    A git failure or timeout means "not in git", never "allow all"."""
    folder = canonical(folder)
    try:
        done = subprocess.run(
            ["git", "-C", str(folder), "rev-parse", "--show-toplevel"],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
        top = Path(done.stdout.strip()) if done.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        top = None
    own = canonical(top) if top and str(top) else folder
    if own in (canonical(Path.home()), Path("/")):
        return None
    return own


def folder_denial(own: Path | None, target: Path) -> str | None:
    resolved = canonical(target)
    if own is not None and covers(own, resolved):
        return None
    if own is None:
        return (
            f"{resolved}: this session's folder is not a work folder, so every"
            " write needs approval."
        )
    return f"{resolved} is outside this session's folder ({own})."


# --[ 3. decision ]-----------------------------------------------------------


def check_grants(event: dict) -> str | None:
    tool_name = event.get("tool_name", "")
    tool_input = event.get("tool_input") or {}
    if tool_name not in FILE_TOOLS and tool_name != "Bash":
        return None
    # No policy: nobody is an agent and no grant exists, so every write
    # outside the session's own folder is asked for (fail closed).
    # A stale policy still knows each agent's folder but no longer vouches
    # for its grants: only the agent's own folder stays open.
    stale = ""
    try:
        found = load_policy()
    except PolicyError as exc:
        if exc.stale is None:
            raise
        found, stale = exc.stale, str(exc)
    cwd = Path(event.get("cwd") or os.getcwd())
    project_dir = Path(os.environ.get("CLAUDE_PROJECT_DIR") or cwd)
    agent_id = found.agent_for_dir(project_dir) if found else None
    if found is not None and agent_id == found.orchestrator:
        return None

    if tool_name == "Bash":
        command = command_of(tool_input)
        targets = shell_targets(command, cwd)
        approval_input = {"command": command}
    else:
        named = file_targets(tool_input)
        # A patch naming no file hides its target, like an opaque shell
        # command: deny. A dict with no path keeps its old meaning (cwd).
        if not named and isinstance(tool_input, str):
            targets = None
        else:
            targets = [cwd / Path(raw).expanduser() for raw in named or [""]]
        approval_input = tool_input

    # Grants name policy agents; a session with none gets no grants.
    unreadable = "" if found is not None else f" ({missing_policy()})"
    if stale:
        unreadable = f" Grants unreadable ({stale}); only home is open."
    gate, orchestrator = display_names()
    if targets is None:
        problem = "the call hides where it writes."
    elif agent_id is None:
        own = own_folder(project_dir)
        reasons = [folder_denial(own, target) for target in targets]
        problem = next((reason for reason in reasons if reason), None)
        if problem is None:
            return None
    else:
        routine_env = found.data.get("routine_env")
        routine = os.environ.get(routine_env) if routine_env else None
        reasons = [
            found.write_denial(agent_id, target, routine, grants=not stale)
            for target in targets
        ]
        problem = next((reason for reason in reasons if reason), None)
        if problem is None:
            return None

    if delegated(found):
        return (
            f"{gate}: write blocked, {problem}{unreadable} Delegated runs can't "
            f"use approvals; report the write to {orchestrator}, who can ask "
            "the operator for a grant."
        )
    approval_id = draft_id(tool_name, approval_input)
    if consume_approval(approval_id):
        return None
    # The writer is known by its project dir, wherever the call ran.
    record_pending(approval_id, tool_name, "write", str(project_dir))
    if cards_on(found):
        return (
            f"{gate}: write blocked, {problem}{unreadable} draft id {approval_id}: "
            f"the operator approves this one write {CARD_MARK} in their "
            "front-end. Wait for it, then retry the identical call; never ask "
            "for a typed code."
        )
    return (
        f"{gate}: write blocked, {problem}{unreadable} draft id {approval_id}: "
        f"the operator may reply `approve {approval_id}` for this one write, "
        "then retry the identical call."
    )


if __name__ == "__main__":
    run_guard(check_grants)
