#!/usr/bin/python3
# ----------------------------------------------------------------------------
#  FILE     session_shell.py
#  PURPOSE  OpenCode's `shell`: run one session command in its org's box.
#  PART OF  retinue
#  CREATED  2026-12-28
# ----------------------------------------------------------------------------
#  WHY      One OpenCode serves every org, so the boundary follows the
#           session (est-11 D1): the record the plugin wrote for
#           OPENCODE_SESSION_ID says the folder, and the folder says the org.
#  READ     Orgs not in services.gate.session_sandbox, and the orchestrator's
#           own folder, run as before. Everything else is boxed or refused.
#  GOTCHA   Fail closed: with the box on for any org, a session with no
#           record, or an instance that cannot be read, runs nothing.
# ----------------------------------------------------------------------------
"""Run `bash` for a session command, inside bubblewrap when its org asks.

Usage (by OpenCode):
    session_shell.py -c <command>
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import box_token
import gate_policy
import grants
import instance
import product
import run_env
import sandbox
import state_paths

SHELL = "/bin/bash"
REFUSED_EXIT = 126
RECORDS_DIR = "session-boxes"
# Written by the gate when the operator releases a command; taken here, once.
RELEASED_DIR = "released-commands"
RELEASE_SECONDS = 300
# A session's temporary folder, seen at the same path by its file tools and
# as /tmp by its commands.
TMP_ROOT = Path("/tmp/opencode")
SESSION_ID_RE = re.compile(r"^ses_[A-Za-z0-9]+$")


class Refused(Exception):
    """The command must not run; the message says why."""


def record_path(loaded, session_id: str) -> Path:
    return state_paths.state_root(loaded.home) / RECORDS_DIR / f"{session_id}.json"


def boxed_orgs(loaded) -> list:
    data = getattr(loaded, "data", None) or {}
    orgs = data.get("services", {}).get("gate", {}).get("session_sandbox") or []
    if not isinstance(orgs, list) or not all(isinstance(o, str) for o in orgs):
        raise Refused("services.gate.session_sandbox must be a list of orgs")
    return orgs


def session_folder(loaded, session_id: str) -> Path:
    if not SESSION_ID_RE.match(session_id):
        raise Refused("this command carries no session id")
    try:
        record = json.loads(record_path(loaded, session_id).read_text())
        return Path(record["folder"]).resolve()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise Refused(f"unknown session {session_id}: no box record") from exc


def take_release(loaded, session_id: str, command_text: str) -> bool:
    """True when the operator released this exact command; the note is spent."""
    name = hashlib.sha256(f"{session_id}\0{command_text}".encode()).hexdigest()
    note = state_paths.state_root(loaded.home) / RELEASED_DIR / name
    try:
        written = note.stat().st_mtime
        note.unlink()
    except OSError:
        return False
    return time.time() - written <= RELEASE_SECONDS


def git_common_dir(folder: Path) -> Path | None:
    done = subprocess.run(
        ["git", "-C", str(folder), "rev-parse", "--git-common-dir"],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode:
        return None
    return (folder / done.stdout.strip()).resolve()


def _homes(loaded) -> dict:
    return {
        Path(a["home"]).expanduser().resolve(): a.get("org")
        for a in loaded.roster["agents"].values()
        if a.get("home")
    }


def session_tmp(session_id: str) -> Path:
    path = TMP_ROOT / session_id
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def plan(
    loaded,
    folder: Path,
    cwd: Path,
    session_id: str | None = None,
    scan: bool = True,
    approved: bool = False,
) -> sandbox.SessionBox | None:
    """The box for a session in `folder`, None when its org is not boxed."""
    orchestrator = loaded.roster["agents"].get(loaded.orchestrator["id"], {})
    home_of_orchestrator = orchestrator.get("home")
    if (
        home_of_orchestrator
        and folder == Path(home_of_orchestrator).expanduser().resolve()
    ):
        return None
    org = loaded.org_of(folder)
    if org not in boxed_orgs(loaded):
        return None
    repo_root = loaded.repo_root().resolve()
    homes = _homes(loaded)
    own = [p for p in (repo_root / org,) if p.is_dir()]
    own += [home for home, owner in homes.items() if owner == org and home.is_dir()]
    foreign = [
        home
        for home, owner in homes.items()
        if owner != org and any(o in home.parents for o in own)
    ]
    agent = grants.agent_for_dir(folder, loaded.roster)
    granted = [
        Path(r["path"]).expanduser()
        for r in grants.load_grants(loaded.home)
        if r["agent"] == agent and r.get("routine") is None
    ]
    granted = [p for p in granted if p.exists()]
    # Engine commands a session runs (workflow.py) read the instance, which
    # lives in the orchestrator's folder, outside this org.
    shared = [loaded.home / n for n in ("instance.json", "roster.json")]
    # The provider reads its login itself; a command never needs to.
    private_dirs, private_files = sandbox.private_paths(
        Path.home(), loaded.claude_config_dirs()
    )
    return sandbox.session_box(
        folder=folder,
        org_folders=own,
        repo_root=repo_root,
        home=Path.home(),
        hidden=[
            gate_policy.OPENCODE_ACCOUNTS_DIR,
            product.data_dir(),
            state_paths.state_root(loaded.home),
            box_token.token_dir(),
            *private_dirs,
        ],
        # Its own org's read-only token; an approved command has the real login.
        revealed=[] if approved else [box_token.token_path(org)],
        git_dir=git_common_dir(folder),
        grants=granted,
        shared=[p for p in shared if p.is_file()],
        foreign=foreign,
        secrets=[
            *(sandbox.secret_files([*own, *granted]) if scan else []),
            *private_files,
        ],
        cwd=cwd,
        tmp=session_tmp(session_id) if session_id else None,
        approved=approved,
    )


def command(
    argv: list[str], session_id: str, cwd: Path, env: dict | None = None
) -> list[str]:
    """The argv to exec for this shell call; `env` gains what the box needs.

    Raises:
        Refused: it must not run.
    """
    plain = [SHELL, *argv]
    try:
        loaded = instance.current()
        if not boxed_orgs(loaded):
            return plain
        folder = session_folder(loaded, session_id)
        text = argv[-1] if len(argv) > 1 and argv[-2] == "-c" else None
        approved = text is not None and take_release(loaded, session_id, text)
        box = plan(loaded, folder, cwd, session_id, approved=approved)
        if box is None:
            return plain
        reason = sandbox.available()
        if reason:
            raise Refused(reason)
        if env is not None and not approved:
            token = box_token.token_path(loaded.org_of(folder))
            if box_token.read_token(token):
                env.update(box_token.git_env(token))
        return [*sandbox.session_argv(box), *plain]
    except (instance.InstanceError, grants.GrantError, ValueError, OSError) as exc:
        raise Refused(str(exc)) from exc


def boxed_env(env: dict) -> dict:
    """What a boxed command inherits: not the server's login, not the
    account's XDG folders, which the box hides."""
    drop = {*run_env.OPENCODE_SERVER_VARS, "OPENCODE_CONFIG"}
    drop |= {"OPENCODE_CONFIG_CONTENT", *sandbox.ESCAPE_ENV}
    accounts = str(gate_policy.OPENCODE_ACCOUNTS_DIR)
    drop |= {
        k for k, v in env.items() if k.startswith("XDG_") and v.startswith(accounts)
    }
    return {k: v for k, v in env.items() if k not in drop}


def main(argv: list[str]) -> int:
    extra: dict = {}
    try:
        session = os.environ.get("OPENCODE_SESSION_ID", "")
        run = command(argv, session, Path.cwd(), extra)
    except Refused as exc:
        print(f"session box: refused, {exc}", file=sys.stderr)
        return REFUSED_EXIT
    env = os.environ
    if run[0] != SHELL:
        env = boxed_env(dict(os.environ)) | extra
    os.execvpe(run[0], run, env)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
