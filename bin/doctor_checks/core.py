"""Shared doctor result types and small context helpers."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import instance
import product
import state_paths

DEFAULT_STATE_DIR = product.state_dir()
GREEN, AMBER, RED = "green", "amber", "red"
RANK = {GREEN: 0, AMBER: 1, RED: 2}
MARK = {GREEN: "✓", AMBER: "!", RED: "✗"}


@dataclass
class Result:
    area: str
    status: str
    evidence: str
    fix: str | None = None
    fix_safe: bool = False
    agent: str | None = None


@dataclass
class Context:
    pointer: Path
    home: Path | None
    loaded: "instance.Instance | None"
    problem: str | None
    claude_json: Path
    unit_dir: Path
    engine_home: Path
    run: Callable[[list], tuple]
    live_sessions: Callable[[], dict]
    # delegate(agent, prompt) -> answer; None means the engine's real one.
    delegate: Callable | None = None
    # Where the health task leaves its record; tests point it at a temp dir.
    state_dir: Path = DEFAULT_STATE_DIR
    # The OpenCode server's session list; None means the installed server.
    server_sessions: Callable[[], list] | None = None


def agents(ctx: Context) -> dict:
    return ctx.loaded.roster.get("agents", {})


def state_root(ctx: Context) -> Path:
    """The runtime state root for this instance (bin/state_paths.py)."""
    return state_paths.state_root(ctx.home, ctx.state_dir)


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def worst_status(results: list) -> str:
    return max((r.status for r in results), key=RANK.get, default=GREEN)
