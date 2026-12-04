# ----------------------------------------------------------------------------
#  FILE     runtime.py
#  PURPOSE  What every engine script shares: the instance's paths, the engine
#           error type, the gate's names, and the harness choice.
#  PART OF  retinue
# ----------------------------------------------------------------------------
#  WHY      Eleven modules imported these from bin/delegate.py, so touching a
#           delegation risked scripts that only wanted INSTANCE_HOME.
#  READ     This is the one module that resolves the instance at import, as
#           delegate.py always did. The pure env builders live in run_env.py,
#           which this module re-exports: headless and the server must not
#           resolve an instance just to build an environment.
#  GOTCHA   delegate.py and spawn.py import the names they use, so a test
#           patch of delegate.ROSTER_PATH bites in delegate only; patch the
#           module whose function reads the name.
# ----------------------------------------------------------------------------
"""The engine's shared runtime: instance paths, error type, gate names."""

import json
import os
from pathlib import Path

import product
import run_env
import state_paths
from instance import current_or_exit
from opencode_gate import DEFAULT_PLUGIN_DIR as OPENCODE_PLUGIN_DIR
from opencode_gate import RETINUE_PLUGIN_DIR

# --[ 1. the instance ]-------------------------------------------------------
#
# Resolved once, like delegate.py always did: every engine command runs with
# the operator's instance, and a missing one stops it at import.

INSTANCE = current_or_exit()
INSTANCE_HOME = INSTANCE.home
ROSTER_PATH = INSTANCE_HOME / "roster.json"
# Runtime state: the instance's old folder or the engine's state folder,
# whichever the migration marker names (state_paths).
STATE_ROOT = state_paths.state_root(INSTANCE_HOME)
SESSIONS_PATH = STATE_ROOT / "sessions.json"
# Append-only, one file per month: which sessions were delegations.
DELEGATIONS_DIR = STATE_ROOT / "delegations"
# Append-only OpenCode spend (bin/ledger.py), one file per month. The folder
# name is spelled out, not imported, to keep this module's imports to
# instance, state_paths, run_env and stdlib; a test keeps it equal to ledger.LEDGER_DIR.
LEDGER_PATH = STATE_ROOT / "opencode-ledger"
# The gate's settings file, injected into plain repos by spawn.py.
GATE_SETTINGS = Path(INSTANCE.service("gate")["settings"])

# --[ 2. the gate's names ]---------------------------------------------------
#
# Phase 1 is subscription-only, and Remote Control refuses these anyway.
PROVIDER_VARS = ("ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
# The gate's contract: the hook files every agent repo must install.
GATE_HOOKS = (
    "guard_secrets.py",
    "guard_external_writes.py",
    "guard_write_grants.py",
    "record_approval.py",
)
# Read by the mailbox tools and the pets pulse: who asked for this run.
SUMMONER_ENV = product.env("SUMMONER")
# Claude Code's switch for which login, settings and transcripts a run uses.
CONFIG_DIR_ENV = "CLAUDE_CONFIG_DIR"
DELEGATED_ENV = INSTANCE.service("gate")["delegated_env"]


class DelegationError(Exception):
    """A delegation that must not run, or that failed."""


# --[ 3. checks shared by the commands ]--------------------------------------


def harness(agent: dict | None) -> str:
    """The harness this agent runs on.

    A record without `harness` runs on OpenCode. Any other value is
    returned as written, so `check_harness` can refuse it by name.
    """
    value = (agent or {}).get("harness", "opencode")
    return value if isinstance(value, str) and value else "opencode"


def check_harness(agent: dict | None) -> None:
    """Refuse an agent whose harness is not OpenCode: Claude Code is retired."""
    name = harness(agent)
    if name != "opencode":
        raise DelegationError(
            f"Refusing to run: the agent names harness {name!r}. OpenCode is "
            "the only harness; remove the 'harness' field or set it to "
            "opencode in roster.json."
        )


def check_provider_env() -> None:
    """Refuse a run when a provider credential is in the environment."""
    present = [var for var in PROVIDER_VARS if os.environ.get(var)]
    if present:
        raise DelegationError(
            f"Refusing to delegate: {', '.join(present)} set; phase 1 runs only "
            "on the subscription login."
        )


def check_gate_installed(home: Path, agent: dict | None = None) -> None:
    """Refuse a run whose harness would not be gated.

    A Claude Code agent needs the gate's hooks in its folder. An OpenCode
    agent needs the engine's gate plugin, which the canary proves live on
    every run; here only its presence is checked, at no cost.
    """
    if harness(agent) == "opencode":
        for folder, what in (
            (OPENCODE_PLUGIN_DIR, "gate"),
            (RETINUE_PLUGIN_DIR, "retinue"),
        ):
            if not (folder / "plugin.ts").exists():
                raise DelegationError(
                    f"Refusing to delegate: the OpenCode {what} plugin is missing "
                    f"from {folder}."
                )
        return
    # settings.local.json counts: in team repos the hooks are personal.
    text = "".join(
        path.read_text()
        for path in (
            home / ".claude/settings.json",
            home / ".claude/settings.local.json",
        )
        if path.exists()
    )
    missing = [hook for hook in GATE_HOOKS if hook not in text]
    if missing:
        raise DelegationError(
            f"Refusing to delegate: {home} does not install the gate's hooks "
            f"({', '.join(missing)})."
        )


def load_sessions(path: Path | None = None) -> dict:
    """Return the stored session ids, or {} when the file is absent.

    Args:
        path: the file to read; the instance's own when None.
    """
    target = SESSIONS_PATH if path is None else path
    if not target.exists():
        return {}
    return json.loads(target.read_text())


def opencode_bin() -> Path | None:
    """The OpenCode executable, or None when nothing resolves.

    The instance owns the lookup; this never resolves the binary itself.
    """
    return INSTANCE.opencode_bin()


__all__ = [
    "CONFIG_DIR_ENV",
    "DELEGATED_ENV",
    "DELEGATIONS_DIR",
    "GATE_HOOKS",
    "GATE_SETTINGS",
    "INSTANCE",
    "INSTANCE_HOME",
    "LEDGER_PATH",
    "OPENCODE_PLUGIN_DIR",
    "PROVIDER_VARS",
    "ROSTER_PATH",
    "SESSIONS_PATH",
    "SUMMONER_ENV",
    "DelegationError",
    "check_gate_installed",
    "check_provider_env",
    "harness",
    "load_sessions",
    "opencode_bin",
    "run_env",
]
