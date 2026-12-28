# ----------------------------------------------------------------------------
#  FILE     run_env.py
#  PURPOSE  Pure builders for the environment a child process is started with.
#  PART OF  retinue
# ----------------------------------------------------------------------------
#  WHY      Four commands built a child's environment on their own, and the
#           shapes drifted. They differ on purpose; their home is here.
#  READ     Pure: no instance, no roster, no engine state. Callers pass the
#           names and paths they know. runtime.py re-exports these, and each
#           module that used to own a builder keeps a forwarding function.
#  GOTCHA   The fixed names win over a caller's `extra`: a delegated run's
#           marker, the account's XDG dirs and OPENCODE_CONFIG are never
#           widened by what a caller happens to pass.
# ----------------------------------------------------------------------------
"""Environment builders shared by the engine's commands."""

import json
import os
from collections.abc import Mapping
from pathlib import Path

# OpenCode launches this instead of `claude`, so the cwd picks the org login.
# Spelling it out keeps this module free of engine imports; a test keeps it
# the same path headless_opencode uses.
CLAUDE_LOGIN_WRAPPER = Path(__file__).resolve().parent / "claude_login.py"
# The credentials an OpenCode session inherits from the caller's shell.
OPENCODE_SERVER_VARS = ("OPENCODE_SERVER_PASSWORD", "OPENCODE_SERVER_USERNAME")
# Marks a run as delegated for the gate, wherever a builder needs the value.
DELEGATED_MARKER = "1"


def claude_env(
    base: Mapping[str, str],
    env_set: Mapping[str, str] | None = None,
    env_drop: tuple[str, ...] = (),
) -> dict[str, str]:
    """Build a Claude child's environment: drop first, then set.

    Args:
        base: the inherited environment; not modified.
        env_set: variables set in the child environment.
        env_drop: variables removed before `env_set` is applied.

    Returns:
        A new dict. Drop-then-set lets a caller replace an inherited name.
    """
    env = dict(base)
    for name in env_drop:
        env.pop(name, None)
    env.update(env_set or {})
    return env


# Every plugin off, OpenCode's own back on: then only the engine's are added,
# so a repo's plugins (listed or in .opencode/plugins) never load.
ONLY = ("-*", "opencode.*")


def pinned_plugins(config_file: Path) -> dict[str, str]:
    """Make the config's plugins the only ones, where no repo can change it.

    A repo's own opencode.json may remove a plugin by id ("-retinue-gate"),
    which would run its sessions ungated; OPENCODE_CONFIG_CONTENT outranks
    it. A plugin listed twice loads once.
    """
    try:
        plugins = json.loads(config_file.read_text()).get("plugins")
    except (OSError, ValueError, AttributeError):
        return {}
    if not plugins:
        return {}
    return {"OPENCODE_CONFIG_CONTENT": json.dumps({"plugins": [*ONLY, *plugins]})}


def opencode_env(
    account: Path,
    config_file: Path,
    base: Mapping[str, str],
    delegated_env: str | None = None,
    extra: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Build an OpenCode child's environment: nine names (ten when delegated),
    plus the pinned plugins when the config lists any.

    Args:
        account: the account directory.
        config_file: file for OPENCODE_CONFIG.
        base: environment to take HOME and PATH from; nothing else is copied.
        delegated_env: the gate's delegation marker, set to "1" when named.
        extra: names the caller sets (the run's agent and run id); the
            fixed names above win over them.

    Returns:
        The complete environment for the opencode process.

    Raises:
        ValueError: base has no HOME, or an empty one.
    """
    home = base.get("HOME", "")
    if not home:
        raise ValueError("cannot build opencode env: HOME is missing or empty")
    # HOME is the caller's real home so tools find their usual dotfiles;
    # the account's login and sessions are isolated by the XDG dirs alone.
    return {
        **(extra or {}),
        "HOME": home,
        "XDG_CONFIG_HOME": str(account / "config"),
        "XDG_DATA_HOME": str(account / "data"),
        "XDG_STATE_HOME": str(account / "state"),
        "XDG_CACHE_HOME": str(account / "cache"),
        "OPENCODE_CONFIG": str(config_file),
        "OPENCODE_DISABLE_CLAUDE_CODE": "1",
        "OPENCODE_CLAUDE_PATH": str(CLAUDE_LOGIN_WRAPPER),
        "PATH": base.get("PATH", ""),
        **pinned_plugins(config_file),
        # Marks the run as delegated for the gate: no approval is recorded
        # from its prompt and no external write is drafted for the operator.
        **({delegated_env: DELEGATED_MARKER} if delegated_env else {}),
    }


def server_env(
    account: Path, config_file: Path, password: str, base: Mapping[str, str]
) -> dict[str, str]:
    """Build the server's environment: opencode_env plus the password.

    Raises:
        ValueError: the password is empty, or base has no HOME.
    """
    if not password:
        raise ValueError("refusing to serve with an empty password")
    env = opencode_env(account, config_file, base)
    env["OPENCODE_SERVER_PASSWORD"] = password
    return env


def opencode_open_env() -> dict:
    """Build the environment of an interactive OpenCode session.

    The caller's environment is not inherited: HOME, PATH and the server
    credentials, when set, and nothing else.
    """
    env = {
        "HOME": os.environ.get("HOME", str(Path.home())),
        "PATH": os.environ["PATH"],
    }
    env.update({k: os.environ[k] for k in OPENCODE_SERVER_VARS if k in os.environ})
    return env


def interactive_claude_env(
    config_dir: Path,
    config_dir_env: str,
    delegated_env: str,
    base: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Build the environment of an interactive `claude` session.

    Args:
        config_dir: the login this session runs under.
        config_dir_env: the variable that names it.
        delegated_env: the gate's delegation marker, dropped: the operator
            types in this session and must be able to approve.
        base: environment to copy; the process's own when None.

    Returns:
        A new dict.
    """
    source = os.environ if base is None else base
    env = {k: v for k, v in source.items() if k != delegated_env}
    # Set explicitly: the caller's shell may sit on the other account.
    env[config_dir_env] = str(config_dir)
    return env


def mailbox_env(
    agent_name: str, run: str, agent_env: str, run_env: str
) -> dict[str, str]:
    """Build the identity a headless mailbox post carries.

    Args:
        agent_name: the agent posting.
        run: this run's id.
        agent_env: the variable that carries the agent.
        run_env: the variable that carries the run.

    Returns:
        The two variables, nothing else.
    """
    return {agent_env: agent_name, run_env: run}
