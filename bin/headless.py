# ----------------------------------------------------------------------------
#  FILE     headless.py
#  PURPOSE  The run description and parsed result every headless run shares.
#  PART OF  retinue
#  CREATED  2026-11-10
# ----------------------------------------------------------------------------
#  WHY      Callers say what to run; headless_opencode.py knows how.
#  READ     Plain values only: nothing here starts a process.
# ----------------------------------------------------------------------------
"""Headless run description (RunSpec) and parsed outcome (RunResult)."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

# --[ 1. run description ]----------------------------------------------------
#
# What a caller hands over and what it gets back. Plain values only; nothing
# here knows which retinue script is asking.


@dataclass(frozen=True)
class RunSpec:
    """Everything one headless run needs.

    Attributes:
        prompt: the request text.
        cwd: working directory of the run.
        max_turns: step cap of the run.
        tools: allowed tool patterns, in the roster's spelling.
        add_dirs: extra folders the run may reach.
        read_dirs: folders and files the run may read but never edit.
        resume: session id to continue, if any.
        env_set: variables set in the child environment.
        env_drop: variables removed before `env_set` is applied.
    """

    prompt: str
    cwd: Path
    max_turns: int
    tools: tuple[str, ...]
    add_dirs: tuple[str, ...] = ()
    read_dirs: tuple[str, ...] = ()
    resume: str | None = None
    env_set: Mapping[str, str] = field(default_factory=dict)
    env_drop: tuple[str, ...] = ()


@dataclass(frozen=True)
class RunResult:
    """The parsed outcome of one run.

    Attributes:
        ok: the reply was readable and not flagged `is_error`.
        text: the reply's `result`, empty when unreadable.
        session_id: the session the run reports, if any.
        subtype: the run's failure kind, if any (see headless_opencode).
        turns: turns used, if reported.
        cost_usd: estimated cost, only when numeric.
        exit_code: the process return code.
        stderr_tail: last 500 chars of stderr, only on a failed parse.
        error_detail: what the run's error event said, so
            a caller can tell a spent quota from a prompt too long.
    """

    ok: bool
    text: str
    session_id: str | None
    subtype: str | None
    turns: int | None
    cost_usd: float | None
    exit_code: int
    stderr_tail: str
    error_detail: str = ""
