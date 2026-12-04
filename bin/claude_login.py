#!/usr/bin/env python3
# ----------------------------------------------------------------------------
#  FILE     claude_login.py
#  PURPOSE  Run claude on the login of the org whose repo we are in.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  WHY      OpenCode launches this in place of `claude` (OPENCODE_CLAUDE_PATH)
#           and can't pick a login itself. Here the cwd decides, so one
#           org's login is never used for another's repo.
#  READ     The cwd-to-org rule lives in Instance.org_of; this only maps the
#           org to its login.
#  GOTCHA   Stay fast and never alter claude's arguments or the binary: it
#           runs on every OpenCode call, and any argv change breaks them.
# ----------------------------------------------------------------------------
"""Exec the real claude with CLAUDE_CONFIG_DIR chosen from the cwd."""

import os
import sys
from pathlib import Path

import claude_cli
import instance

EXIT_NOT_FOUND = 127

# --[ 1. login for a cwd ]-----------------------------------------------------
#
# Pure: instance and cwd in, directory out. Asks the instance which org
# owns the cwd; assumes cwd is already resolved.


def login_dir_for(loaded, cwd: Path) -> Path:
    """Return the Claude config dir for the agent whose home holds cwd.

    Args:
        loaded: the loaded instance.
        cwd: working directory, already resolved.

    Returns:
        That agent's org login, else the org login of the folder under the
        repo root, else the default.
    """
    org = loaded.org_of(cwd)
    return loaded.claude_config_dir(org) if org else instance.DEFAULT_CLAUDE_DIR


# --[ 2. entry point ]---------------------------------------------------------
#
# Hands off to the real claude via execv: no child process, same pid.


def main(argv: list[str] | None = None) -> int:
    """Exec claude with every argument unchanged; returns only on failure."""
    args = sys.argv[1:] if argv is None else argv
    try:
        login_dir = login_dir_for(instance.current(), Path.cwd().resolve())
    except instance.InstanceError as exc:
        # Better to run on the default login than to break OpenCode.
        print(
            f"claude_login: {exc}; using {instance.DEFAULT_CLAUDE_DIR}",
            file=sys.stderr,
        )
        login_dir = instance.DEFAULT_CLAUDE_DIR
    os.environ["CLAUDE_CONFIG_DIR"] = str(login_dir)
    binary = str(claude_cli.CLAUDE_BIN)
    try:
        os.execv(binary, [binary, *args])
    except OSError as exc:
        print(f"claude_login: cannot run {binary}: {exc}", file=sys.stderr)
        return EXIT_NOT_FOUND


if __name__ == "__main__":
    sys.exit(main())
