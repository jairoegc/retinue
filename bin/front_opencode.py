#!/usr/bin/env python3
# ----------------------------------------------------------------------------
#  FILE     front_opencode.py
#  PURPOSE  The executable a front-end starts as its OpenCode: gated or nothing.
#  PART OF  retinue
#  CREATED  2026-12-28
# ----------------------------------------------------------------------------
#  WHY      The front-end manages the only OpenCode server (est-6 D1). This
#           sets the pinned binary, the account, the plugins and the outer box
#           that oc_serve.py sets today, and execs.
#  READ     Arguments and the front-end's own OpenCode variables (its server
#           password, its config) pass through; ours outrank its config.
#  GOTCHA   stdout belongs to the front-end, which reads it. Refusals go to
#           stderr and start nothing.
# ----------------------------------------------------------------------------
"""Start the pinned OpenCode for a front-end, with the gate loaded."""

import json
import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

import instance
import oc_serve
import run_env
import session_shell
from headless_opencode import DEFAULT_ACCOUNTS_ROOT
from opencode_gate import DEFAULT_PLUGIN_DIR, RETINUE_PLUGIN_DIR

# Its own account while our server unit still runs: two servers never share a
# database.
ACCOUNT = "front"
CONTENT = "OPENCODE_CONFIG_CONTENT"
# 2.x reads the first; the second is what our own unit sets.
FRONT_END_PREFIXES = ("OPENCODE_PASSWORD", "OPENCODE_SERVER_")
VERSION_SECONDS = 30
EXIT_REFUSED = 1


class Refused(Exception):
    """Why OpenCode must not start."""


def pinned_binary(loaded) -> str:
    """The instance's OpenCode, checked to still be the version its path names
    (`.../<version>/bin/opencode`), so a self-update is caught."""
    binary = instance.require_opencode_bin(loaded)
    pinned = binary.parent.parent.name
    done = subprocess.run(
        [str(binary), "--version"],
        capture_output=True,
        text=True,
        timeout=VERSION_SECONDS,
        check=False,
    )
    # Prints "opencode v2.6.7".
    words = done.stdout.split()
    found = words[-1].removeprefix("v") if words else ""
    if done.returncode != 0 or found != pinned:
        raise Refused(
            f"pinned OpenCode is {pinned}, {binary} says {found or 'nothing'}"
        )
    return str(binary)


def environment(base: Mapping[str, str], account: Path, config_file: Path) -> dict:
    """The account environment, plus what the front-end set for its server."""
    env = run_env.opencode_env(account, config_file, base)
    env.update({k: v for k, v in base.items() if k.startswith(FRONT_END_PREFIXES)})
    theirs = json.loads(base.get(CONTENT) or "{}")
    ours = json.loads(env.get(CONTENT) or "{}")
    env[CONTENT] = json.dumps({**theirs, **ours, "automations": False})
    return env


def prepare(args: list, base: Mapping[str, str], root: Path = DEFAULT_ACCOUNTS_ROOT):
    """Return (argv, env) to exec.

    Raises:
        Refused: the version, a plugin or the box is not as it must be.
    """
    loaded = instance.current()
    binary = pinned_binary(loaded)
    for plugin in (DEFAULT_PLUGIN_DIR, RETINUE_PLUGIN_DIR):
        if not Path(plugin).is_dir():
            raise Refused(f"plugin missing: {plugin}")
    account, config_file = oc_serve.prepare_server(
        root,
        loaded.home,
        loaded.roster,
        DEFAULT_PLUGIN_DIR,
        loaded.shared_config(),
        name=ACCOUNT,
    )
    env = environment(base, account, config_file)
    orgs = session_shell.boxed_orgs(loaded)
    return oc_serve.box_server([binary, *args], orgs, Path.home(), env), env


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    try:
        command, env = prepare(args, os.environ)
    except (
        Refused,
        ValueError,
        OSError,
        subprocess.TimeoutExpired,
        instance.InstanceError,
        session_shell.Refused,
    ) as exc:
        print(f"retinue refused to start OpenCode: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    os.execvpe(command[0], command, env)


if __name__ == "__main__":
    sys.exit(main())
