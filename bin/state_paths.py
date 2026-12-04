# ----------------------------------------------------------------------------
#  FILE     state_paths.py
#  PURPOSE  Where runtime state lives: the one resolver every script uses.
#  PART OF  retinue
#  CREATED  2026-12-01
# ----------------------------------------------------------------------------
#  WHY      Runtime state (sessions, spawned, delegations, schedule, dev
#           tasks, health, ledgers, brief runs, knowledge proposals) moves
#           out of the instance into the engine's state folder. Until the
#           migration (bin/migrate_state.py) writes its marker, the old
#           `<instance>/shared-context` stays the root; after it, the state
#           folder is. The loader reads only the marked location, never both.
#  READ     state_root(home) is the root; state_path(home, "sessions.json")
#           a file in it. The roster's `state_files` keys are relative to it.
#  GOTCHA   The brief's preferences are configuration, not state: they live
#           in the instance's `brief/preferences.md` once that exists, and
#           are read from the state root only until then.
#  GOTCHA   Stdlib plus product only: the gate policy writer and the doctor
#           import it, and modules resolve their paths at import. The suite
#           repoints default_state() at an empty folder in conftest, so no
#           test ever sees this machine's marker.
# ----------------------------------------------------------------------------
"""Resolve runtime state paths: the old instance folder or the state folder."""

from __future__ import annotations

import json
from pathlib import Path

import product

MIGRATION = "instance-slim"
MARKER_NAME = f"{MIGRATION}.json"
MOVED = "moved"
# The folder inside the instance that held state before the move.
OLD_FOLDER = "shared-context"
# Brief preferences: the roster key (relative to the state root) and the
# configuration location inside the instance.
PREFERENCES_KEY = "checks/brief/preferences.md"
CONFIG_PREFERENCES = "brief/preferences.md"


def default_state() -> Path:
    """The engine's state folder; a function so tests can repoint it."""
    return product.state_dir()


def marker_path(state: Path | None = None) -> Path:
    return (state or default_state()) / "migrations" / MARKER_NAME


def read_marker(state: Path | None = None) -> dict | None:
    """The marker's record, or None when absent or unreadable."""
    try:
        data = json.loads(marker_path(state).read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def moved(state: Path | None = None) -> bool:
    record = read_marker(state)
    return record is not None and record.get("state") == MOVED


def old_root(home: Path) -> Path:
    return Path(home) / OLD_FOLDER


def state_root(home: Path, state: Path | None = None) -> Path:
    """The one folder runtime state is read from and written to."""
    state = state or default_state()
    return state if moved(state) else old_root(home)


def state_path(home: Path, relative: str, state: Path | None = None) -> Path:
    return state_root(home, state) / relative


def preferences_path(home: Path, state: Path | None = None) -> Path:
    """The brief's preferences: the instance's copy, else the state root's."""
    config = Path(home) / CONFIG_PREFERENCES
    if config.exists():
        return config
    return state_path(home, PREFERENCES_KEY, state)
