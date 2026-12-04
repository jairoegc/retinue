# ----------------------------------------------------------------------------
#  FILE     product.py
#  PURPOSE  The product's name, and every identifier derived from it.
#  PART OF  retinue
#  CREATED  2026-11-21
# ----------------------------------------------------------------------------
#  WHY      Units, env variables, plugin tool ids, entry keys and the
#           config/state/data folders all carry the product's name. They are
#           built here, so a rename is one constant plus a machine migration
#           (bin/migrate_name.py). gate/opencode/product.ts is the plugin's
#           twin; tests/test_product.py keeps the two equal.
#  GOTCHA   Folders are functions, read at call time: modules compute their
#           paths at import, and tests point HOME at a temp dir before that.
#  GOTCHA   Runs on system python3 (3.10) and inside the gate's hooks:
#           stdlib only, no imports from the engine.
# ----------------------------------------------------------------------------
"""The product name and the identifiers derived from it."""

from __future__ import annotations

from pathlib import Path

NAME = "retinue"
TITLE = "Retinue"
ENV_PREFIX = NAME.upper() + "_"
UNIT_PREFIX = NAME + "-"
TOOL_PREFIX = NAME + "_"


def env(name: str) -> str:
    """An environment variable: env("AGENT") is `<NAME>_AGENT`."""
    return ENV_PREFIX + name


def unit(name: str) -> str:
    """A systemd user unit or other dashed id: unit("pulse.service")."""
    return UNIT_PREFIX + name


def tool(name: str) -> str:
    """An OpenCode plugin tool id: tool("spawn")."""
    return TOOL_PREFIX + name


def config_dir() -> Path:
    return Path.home() / ".config" / NAME


def state_dir() -> Path:
    return Path.home() / ".local" / "state" / NAME


def data_dir() -> Path:
    return Path.home() / ".local" / "share" / NAME


def pointer() -> Path:
    """The one pointer to the instance: a symlink to its repo."""
    return config_dir() / "instance"


# The plugin's tool suffixes, in the order the plugin registers them.
TOOLS = ("spawn", "close", "message", "inbox", "await", "task", "knowledge")
