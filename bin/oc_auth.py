# ----------------------------------------------------------------------------
#  FILE     oc_auth.py
#  PURPOSE  Run `opencode auth ...` against the operator's server account,
#           or against the delegation accounts of one provider.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  WHY      A provider key must land in the same login store the server and
#           delegated runs read, and only the operator may type it.
#  READ     The key is typed at OpenCode's hidden prompt. `--answer` would
#           put it on a command line, so it is refused. Options (--root,
#           --opencode-bin, --account, --org) go BEFORE the opencode args.
#  READ     --account PROVIDER logs in the delegation accounts
#           (`<provider>-<org>`) instead of the server's: by default every
#           org whose provider list names PROVIDER, one prompt each. Each
#           account keeps its own store (design D6), so a key typed once
#           cannot serve two orgs.
#  GOTCHA   The process is replaced (execve), not wrapped: no pipes, no
#           capture, so the terminal stays attached to the prompt. With
#           several accounts each login is a child with the terminal
#           inherited, never captured.
#  GOTCHA   Every login runs --standalone. OpenCode's managed service takes
#           one fixed port (49374) whatever the XDG dirs, so the second
#           account's login finds the first account's service on it and
#           exits 1. A private server gives each login its own.
# ----------------------------------------------------------------------------
"""Usage: python3 bin/oc_auth.py [--root DIR] [--opencode-bin PATH] <args>

Example: python3 bin/oc_auth.py auth login deepseek
         python3 bin/oc_auth.py --account deepseek [--org agents]
"""

import argparse
import logging
import os
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

import instance
import oc_serve
from headless_opencode import (
    DEFAULT_ACCOUNTS_ROOT,
    account_dir,
    opencode_env,
    prepare_account,
)
from opencode_gate import DEFAULT_PLUGIN_DIR
from opencode_providers import provider_blocks
from provider_policy import opencode_provider_of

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
        inherited besides HOME and PATH; argv asks for a private server
        unless the caller already named a server.
    """
    env = opencode_env(account, config_file, base_env)
    return [opencode_bin, *private_server(args)], env


def private_server(args: list[str]) -> list[str]:
    """Return args that run a private server instead of the managed one.

    An explicit `--server` (another server URL) is left alone, so a login
    can still target a server the operator names.
    """
    if any(a == "--standalone" or a.startswith("--server") for a in args):
        return list(args)
    return ["--standalone", *args]


def refusal(args: list[str]) -> str | None:
    """Return why these args are refused, or None when they are fine."""
    if not args:
        return "give the opencode arguments, e.g. auth login deepseek"
    if any(a == ANSWER_FLAG or a.startswith(ANSWER_FLAG + "=") for a in args):
        return "--answer refused: type the key at OpenCode's hidden prompt"
    return None


def account_orgs(roster: dict, provider: str, named: list[str]) -> list[str]:
    """Return the orgs whose delegation accounts a login covers.

    Args:
        roster: the instance roster.
        provider: the roster provider id.
        named: the orgs given with --org; empty means every org whose
            provider list names the provider.

    Returns:
        The orgs, in roster order when none were named.
    """
    if named:
        return list(dict.fromkeys(named))
    listed = roster.get("org_providers") or {}
    return [org for org, providers in listed.items() if provider in providers]


def default_args(provider: str) -> list[str]:
    """Return `auth login <opencode id>` for a provider given no opencode args."""
    return ["auth", "login", opencode_provider_of(provider)]


def account_block(roster: dict, provider: str) -> dict:
    """Return the account's `provider` mapping, as a delegation writes it."""
    opencode_id = opencode_provider_of(provider)
    block = provider_blocks(roster).get(opencode_id)
    return {opencode_id: block} if block else {}


# --[ 2. main ]----------------------------------------------------------------


def _parse(argv: list[str] | None) -> tuple[argparse.Namespace, list[str]]:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ACCOUNTS_ROOT)
    # No default: the instance's resolution runs after parsing, so --help works
    # on a machine where nothing resolves.
    parser.add_argument("--opencode-bin")
    # A provider's delegation accounts instead of the server's.
    parser.add_argument("--account", metavar="PROVIDER")
    parser.add_argument("--org", action="append", default=[])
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
    if options.org and not options.account:
        logger.error("--org needs --account PROVIDER")
        return EXIT_REFUSED
    if options.account and not args:
        args = default_args(options.account)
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

    if options.account:
        return login_accounts(current, options, args, opencode_bin)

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


def login_accounts(current, options, args: list[str], opencode_bin: str) -> int:
    """Run opencode on each delegation account of one provider.

    Returns:
        0 when every login exited 0, else the first failing exit code; 2 when
        no org lists the provider.
    """
    provider = options.account
    roster = current.roster
    try:
        orgs = account_orgs(roster, provider, options.org)
        accounts = [account_dir(provider, org, options.root) for org in orgs]
    except ValueError as exc:
        logger.error("%s", exc)
        return EXIT_REFUSED
    if not accounts:
        logger.error("no org lists %s in org_providers; name one with --org", provider)
        return EXIT_REFUSED
    block = account_block(roster, provider)
    prepared = []
    for account in accounts:
        # The same config a delegation writes, so the login lands where the
        # run reads it.
        config_file = prepare_account(
            account,
            current.home,
            DEFAULT_PLUGIN_DIR,
            block,
            current.shared_config(),
            current.opencode_websearch(),
        )
        command, env = build_invocation(
            args, account, config_file, opencode_bin, os.environ
        )
        prepared.append((account, command, env))
    if len(prepared) == 1:
        account, command, env = prepared[0]
        print(f"login store: {account.name}", file=sys.stderr)
        os.execve(opencode_bin, command, env)
    failed = 0
    for number, (account, command, env) in enumerate(prepared, 1):
        print(
            f"[{number}/{len(prepared)}] login store: {account.name}", file=sys.stderr
        )
        # Terminal inherited, nothing captured: the prompt stays the operator's.
        code = subprocess.run(command, env=env, check=False).returncode
        if code and not failed:
            failed = code
    return failed


if __name__ == "__main__":
    sys.exit(main())
