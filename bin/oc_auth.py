# ----------------------------------------------------------------------------
#  FILE     oc_auth.py
#  PURPOSE  Run `opencode auth ...` against the operator's server account.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  WHY      A provider key must land in the same login store the server and
#           delegated runs read, and only the operator may type it.
#  READ     The key is typed at OpenCode's hidden prompt. `--answer` would
#           put it on a command line, so it is refused. Options (--root,
#           --opencode-bin) go BEFORE the opencode args.
#  GOTCHA   The process is replaced (execve), not wrapped: no pipes, no
#           capture, so the terminal stays attached to the prompt.
# ----------------------------------------------------------------------------
"""Usage: python3 bin/oc_auth.py [--root DIR] [--opencode-bin PATH] <args>

Example: python3 bin/oc_auth.py auth login deepseek
"""

import argparse
import logging
import os
import shutil
import sys
from collections.abc import Mapping
from pathlib import Path

import instance
import oc_serve
from headless_opencode import DEFAULT_ACCOUNTS_ROOT, opencode_env
from opencode_gate import DEFAULT_PLUGIN_DIR

logger = logging.getLogger(__name__)

EXIT_NO_BINARY = 1
EXIT_REFUSED = 2
ANSWER_FLAG = "--answer"

# --[ 1. invocation ]---------------------------------------------------------
#
# Pure part: argv and environment, nothing touches the disk. The env is the
# server's, minus OPENCODE_SERVER_PASSWORD: a login needs no server.


def build_invocation(
    args: list[str],
    account: Path,
    config_file: Path,
    opencode_bin: str,
    base_env: Mapping[str, str],
) -> tuple[list[str], dict[str, str]]:
    """Return the argv and environment that run opencode on the account.

    Args:
        args: the arguments for opencode, e.g. `auth login deepseek`.
        account: the server account directory.
        config_file: the account's opencode.json.
        opencode_bin: path of the opencode executable.
        base_env: environment to take HOME and PATH from.

    Returns:
        (argv, env). The env holds the account's XDG dirs and nothing
        inherited besides HOME and PATH.
    """
    env = opencode_env(account, config_file, base_env)
    return [opencode_bin, *args], env


def refusal(args: list[str]) -> str | None:
    """Return why these args are refused, or None when they are fine."""
    if not args:
        return "give the opencode arguments, e.g. auth login deepseek"
    if any(a == ANSWER_FLAG or a.startswith(ANSWER_FLAG + "=") for a in args):
        return "--answer refused: type the key at OpenCode's hidden prompt"
    return None


# --[ 2. main ]----------------------------------------------------------------


def _parse(argv: list[str] | None) -> tuple[argparse.Namespace, list[str]]:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ACCOUNTS_ROOT)
    # No default: the instance's resolution runs after parsing, so --help works
    # on a machine where nothing resolves.
    parser.add_argument("--opencode-bin")
    # Everything after the first non-option goes to opencode untouched.
    return parser.parse_known_args(argv)


def resolve_binary(current, declared: str | None) -> str | None:
    """Return the opencode executable: the flag first, else the instance."""
    if declared:
        # A bare name goes through PATH; an absolute path is checked itself.
        return shutil.which(declared)
    found = current.opencode_bin()
    return str(found) if found else None


def main(argv: list[str] | None = None) -> int:
    """Prepare the account and replace this process with opencode.

    Returns:
        An exit code, only when opencode was not started.
    """
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    options, args = _parse(argv)
    problem = refusal(args)
    if problem:
        logger.error("%s", problem)
        return EXIT_REFUSED

    current = instance.current_or_exit()
    try:
        opencode_bin = resolve_binary(current, options.opencode_bin)
    except instance.InstanceError as exc:
        logger.error("%s", exc)
        return EXIT_NO_BINARY
    if not opencode_bin:
        logger.error("%s", instance.OPENCODE_MISSING)
        return EXIT_NO_BINARY

    # The provider blocks must exist in the config: a login target has to be
    # a configured provider.
    account, config_file = oc_serve.prepare_server(
        options.root, current.home, current.roster, DEFAULT_PLUGIN_DIR
    )
    command, env = build_invocation(
        args, account, config_file, opencode_bin, os.environ
    )
    store = account / "data" / "opencode" / "opencode.db"
    print(f"login store: {store}", file=sys.stderr)
    os.execve(opencode_bin, command, env)
    return 0  # unreachable: execve replaces the process


if __name__ == "__main__":
    sys.exit(main())
