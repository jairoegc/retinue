# ----------------------------------------------------------------------------
#  FILE     box_token.py
#  PURPOSE  The read-only GitHub token a boxed session of one org reads with.
#  PART OF  retinue
#  CREATED  2026-12-28
# ----------------------------------------------------------------------------
#  WHY      A session's box hides git's stored login, so `fetch` and `pull`
#           need one of their own that cannot write (est-11, operator's
#           choice). One file per org; a box shows only its own org's.
#  READ     ~/.config/<product>/box-tokens/<org>, mode 600, the token alone.
#  GOTCHA   Run `set` and `check` yourself, in a terminal: the token is typed
#           at a prompt and never belongs in a session.
# ----------------------------------------------------------------------------
"""Store and check the per-org token of boxed sessions.

Usage:
    python3 bin/box_token.py set <org>
    python3 bin/box_token.py check <org>
"""

import argparse
import getpass
import os
import subprocess
import sys
from pathlib import Path

import instance
import product

GITHUB = "https://github.com"
TIMEOUT_SECONDS = 30


def token_dir() -> Path:
    return product.config_dir() / "box-tokens"


def token_path(org: str) -> Path:
    if not org or "/" in org or org.startswith("."):
        raise ValueError(f"not an org name: {org!r}")
    return token_dir() / org


def read_token(path: Path) -> str | None:
    try:
        return path.read_text().strip() or None
    except OSError:
        return None


def git_env(path: Path) -> dict:
    """What makes git and gh read GitHub with the token in `path` and nothing
    else. The token itself is only in GH_TOKEN: never in an argument."""
    helper = (
        '!f() { test "$1" = get && printf "username=x-access-token\\npassword=%s\\n" '
        f"\"$(cat '{path}')\"; }}; f"
    )
    key = f"credential.{GITHUB}.helper"
    env = {
        "GIT_CONFIG_COUNT": "2",
        # An empty helper drops the ones configured before it.
        "GIT_CONFIG_KEY_0": key,
        "GIT_CONFIG_VALUE_0": "",
        "GIT_CONFIG_KEY_1": key,
        "GIT_CONFIG_VALUE_1": helper,
        "GIT_TERMINAL_PROMPT": "0",
    }
    token = read_token(path)
    if token:
        env["GH_TOKEN"] = token
    return env


def save(org: str, token: str) -> Path:
    path = token_path(org)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(handle, "w") as fh:
        fh.write(token + "\n")
    path.chmod(0o600)
    return path


def github_repos(folder: Path) -> list:
    """Repos directly under an org's folder whose origin is GitHub over HTTPS."""
    found = []
    for repo in sorted(folder.glob("*")):
        if not (repo / ".git").exists():
            continue
        done = subprocess.run(
            ["git", "-C", str(repo), "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            check=False,
        )
        if done.stdout.startswith("https://") and "github.com/" in done.stdout:
            found.append(repo)
    return found


def _git(repo: Path, env: dict, *args: str) -> bool:
    try:
        done = subprocess.run(
            ["git", "-C", str(repo), *args],
            env=env,
            capture_output=True,
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False
    return done.returncode == 0


def check(org: str, folder: Path) -> int:
    path = token_path(org)
    if not read_token(path):
        print(f"no token: python3 bin/box_token.py set {org}", file=sys.stderr)
        return 1
    env = {**os.environ, **git_env(path)}
    readable = []
    repos = github_repos(folder)
    for repo in repos:
        ok = _git(repo, env, "ls-remote", "--heads", "origin")
        print(f"{'reads ' if ok else 'CANNOT'} {repo.name}")
        if ok:
            readable.append(repo)
    # A dry run asks GitHub for write access and sends nothing.
    probe = ("push", "--dry-run", "origin", "HEAD:refs/heads/box-token-probe")
    writes = bool(readable) and _git(readable[0], env, *probe)
    if writes:
        print("WARNING: this token can write. Make it read-only on GitHub.")
    print(f"{len(readable)} of {len(repos)} GitHub repos readable")
    return 0 if len(readable) == len(repos) and not writes else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="box_token.py")
    parser.add_argument("action", choices=("set", "check"))
    parser.add_argument("org")
    args = parser.parse_args(argv)
    loaded = instance.current_or_exit()
    if args.org not in loaded.data["orgs"]:
        print(f"unknown org {args.org!r}", file=sys.stderr)
        return 1
    if args.action == "check":
        return check(args.org, loaded.repo_root() / args.org)
    token = getpass.getpass(f"Read-only GitHub token for {args.org}: ").strip()
    if not token:
        print("nothing typed", file=sys.stderr)
        return 1
    print(f"saved {save(args.org, token)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
