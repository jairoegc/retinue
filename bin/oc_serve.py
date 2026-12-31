# ----------------------------------------------------------------------------
#  FILE     oc_serve.py
#  PURPOSE  The account, config and outer box of the front-end's OpenCode.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  WHY      The front-end manages the only OpenCode server (est-6). What it
#           runs under is built here: bin/front_opencode.py starts it, and
#           bin/oc_auth.py logs providers into the same account.
#  GOTCHA   Writes only inside the account directory. Session rules come
#           from the session hook at runtime, never from a file here.
# ----------------------------------------------------------------------------
"""Prepare the OpenCode account, config and box."""

import json
from pathlib import Path

import product
import sandbox
from headless_opencode import account_dir, prepare_account
from opencode_gate import plugin_list
from opencode_providers import provider_blocks

# The account folder is `<ACCOUNT>-<product>`: logins and session history.
ACCOUNT = "front"
SESSION_SHELL = Path(__file__).resolve().parent / "session_shell.py"

# --[ 1. config ]--------------------------------------------------------------
#
# Single source of the server's opencode.json. Roster blocks win over the
# built-in default for the same OpenCode provider id. No default model: one is
# picked per session.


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
    name: str = ACCOUNT,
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


# --[ 3. the outer box ]-------------------------------------------------------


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
