# ----------------------------------------------------------------------------
#  FILE     oc_serve.py
#  PURPOSE  Serve ONE OpenCode server for the operator, all repos/providers.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  WHY      The phone/web UI needs one long-lived `opencode serve`; this
#           builds its account and config, then runs it.
#  READ     The server password arrives in the environment (the unit reads it
#           from the account's env file) or is typed at a hidden prompt when
#           there is a terminal. It goes only into the child's environment:
#           never argv, a file or a log line. ORCH_SERVE_PASSWORD is a TEST
#           HOOK so tests run unattended; it is not a supported way to
#           configure the server.
#  GOTCHA   Writes only inside the account directory. Session rules come
#           from the session hook at runtime, never from a file here.
# ----------------------------------------------------------------------------
"""Start `opencode serve` for the operator with the gate plugin loaded."""

import argparse
import getpass
import json
import logging
import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

import instance
import product
import run_env
import sandbox
import session_shell
from headless_opencode import (
    DEFAULT_ACCOUNTS_ROOT,
    account_dir,
    prepare_account,
)
from opencode_gate import DEFAULT_PLUGIN_DIR, plugin_list
from opencode_providers import provider_blocks

logger = logging.getLogger(__name__)

DEFAULT_PORT = 4096
SERVER_USERNAME = "opencode"  # the server only accepts this username
SESSION_SHELL = Path(__file__).resolve().parent / "session_shell.py"
PASSWORD_ENV = "OPENCODE_SERVER_PASSWORD"  # what the unit supplies
PASSWORD_ENV_HOOK = "ORCH_SERVE_PASSWORD"  # test hook only, see header
EXIT_REFUSED = 1

# --[ 1. config ]--------------------------------------------------------------
#
# Single source of the server's opencode.json. Roster blocks win over the
# built-in default for the same OpenCode provider id. No default model: the
# operator picks one per session in the UI.


def build_config(roster: dict, plugin_dir: Path) -> dict:
    """Build the server's opencode config from the roster.

    Args:
        roster: the instance roster; providers.<id>.opencode and .prices
            are read (see opencode_providers.provider_blocks).
        plugin_dir: gate plugin directory to load.

    Returns:
        The config mapping: schema, plugins, provider and agent.
    """
    return {
        "$schema": "https://opencode.ai/config.json",
        "plugins": plugin_list(plugin_dir),
        "provider": provider_blocks(roster),
        # The title request bypasses the plugin's context hook and carries
        # the first user message to the provider (session-context NOTES).
        "agent": {"title": {"disable": True}},
        "automations": False,
    }


# --[ 2. prepare ]-------------------------------------------------------------
#
# Owns the account dir and its opencode.json. Rules are not its business:
# the session hook assembles them per session.


def prepare_server(
    root: Path,
    instance_root: Path,
    roster: dict,
    plugin_dir: Path,
    shared_config: tuple[str, ...] = (),
    name: str = "server",
) -> tuple[Path, Path]:
    """Create the server account and its config.

    Idempotent.

    Args:
        root: parent of all OpenCode account directories.
        instance_root: the instance directory (the account's working repo).
        roster: the instance roster.
        plugin_dir: gate plugin directory to load.
        shared_config: ~/.config folders every session's tools must see.

    Returns:
        (account directory, opencode.json path).
    """
    account = account_dir(name, product.NAME, root)
    config = build_config(roster, plugin_dir)
    config_file = prepare_account(
        account,
        instance_root,
        plugin_dir,
        config["provider"],
        shared_config,
    )
    # prepare_account writes only provider and plugins; add the rest of the
    # server config (title agent off) to the file it wrote.
    written = json.loads(config_file.read_text())
    written["agent"] = config["agent"]
    config_file.write_text(json.dumps(written, indent=2))
    return account, config_file


# --[ 3. env and command ]-----------------------------------------------------


def server_env(
    account: Path, config_file: Path, password: str, base: Mapping[str, str]
) -> dict[str, str]:
    """Build the server's environment: opencode_env plus the password.

    Raises:
        ValueError: the password is empty, or base has no HOME.
    """
    return run_env.server_env(account, config_file, password, base)


def server_command(opencode_bin: str, hostname: str, port: int) -> list[str]:
    """Return the `opencode serve` argv."""
    return [opencode_bin, "serve", "--hostname", hostname, "--port", str(port)]


def box_server(command: list, orgs: list, home: Path, env: dict) -> list:
    """With orgs in services.gate.session_sandbox, point OpenCode's shell at
    the session wrapper, tell the plugin the box is on, and run the process
    in the outer box. With none, nothing changes.

    The shell is set in OPENCODE_CONFIG_CONTENT: a repo's own opencode.json
    overrides the config file, and only this outranks it.

    Raises:
        ValueError: the box is wanted and cannot be built.
    """
    if not orgs:
        return command
    reason = sandbox.available()
    if reason:
        raise ValueError(f"session_sandbox is on and {reason}")
    content = json.loads(env.get("OPENCODE_CONFIG_CONTENT") or "{}")
    content["shell"] = str(SESSION_SHELL)
    env["OPENCODE_CONFIG_CONTENT"] = json.dumps(content)
    env[product.env("SESSION_BOX")] = "1"
    return [*sandbox.outer_argv(home), *command]


# --[ 4. main ]---------------------------------------------------------------


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hostname", required=True, help="address to listen on")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--root", type=Path, default=DEFAULT_ACCOUNTS_ROOT)
    # No argparse default: the instance's resolution runs after parsing, so a
    # broken instance cannot break --help.
    parser.add_argument("--opencode-bin")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Prepare the server and run it until it stops; return its exit code."""
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    args = _parse(argv)
    current = instance.current_or_exit()
    # An installed unit always passes an absolute --opencode-bin; the flag wins.
    try:
        opencode_bin = args.opencode_bin or str(instance.require_opencode_bin(current))
    except instance.InstanceError as exc:
        logger.error("%s", exc)
        return EXIT_REFUSED
    password = (
        os.environ.get(PASSWORD_ENV)
        or os.environ.get(PASSWORD_ENV_HOOK)
        or getpass.getpass("Server password: ")
    )
    if not password:
        logger.error("empty password refused")
        return EXIT_REFUSED

    account, config_file = prepare_server(
        args.root,
        current.home,
        current.roster,
        DEFAULT_PLUGIN_DIR,
        current.shared_config(),
    )
    env = server_env(account, config_file, password, os.environ)
    print(f"serving OpenCode on http://{args.hostname}:{args.port}")
    print(f"username: {SERVER_USERNAME}; stop with Ctrl-C")
    # cwd decides which project the web UI lists first: the instance repo.
    command = server_command(opencode_bin, args.hostname, args.port)
    try:
        orgs = session_shell.boxed_orgs(current)
        command = box_server(command, orgs, Path.home(), env)
    except (ValueError, session_shell.Refused) as exc:
        logger.error("%s", exc)
        return EXIT_REFUSED
    return subprocess.call(command, cwd=current.home, env=env)


if __name__ == "__main__":
    sys.exit(main())
