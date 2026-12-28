# ----------------------------------------------------------------------------
#  FILE     sandbox.py
#  PURPOSE  The bubblewrap prefix of a headless run and of a session command.
#  PART OF  retinue
#  CREATED  2026-12-08
# ----------------------------------------------------------------------------
#  WHY      headless-run-sandbox: text guards (the gate's and OpenCode's) let
#           rewritten pushes through; a read-only root with hidden
#           credentials stopped all of them in the spike.
#  READ     Pure except `available()`: paths in, argv out. Mount order is
#           bwrap's argv order: read-only root, hides, then the writable
#           binds, so the run's own account reappears inside the hidden
#           accounts root. A writable bind inside any other hidden path is
#           refused, never silently allowed.
#  GOTCHA   bwrap fails on a missing mount source: absent paths are skipped
#           for hides and refused for writable binds.
# ----------------------------------------------------------------------------
"""Build the bwrap argv prefix for a run or for a session's shell command."""

import os
import re
import shutil
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from gate_policy import FRONT_END_STORES

BWRAP = "bwrap"
SUBTYPE_SANDBOX_UNAVAILABLE = "sandbox-unavailable"
# Home-relative credential stores no headless run needs. The secrets store,
# SSH keys, git's stored HTTPS logins and the GitHub CLI login.
HIDDEN_DIRS = (".secrets", ".ssh", ".config/gh")
HIDDEN_FILES = (".git-credentials", ".netrc")
# Git must fail, not wait for a password nobody types.
GIT_NO_PROMPT = {"GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "/bin/false"}


@dataclass(frozen=True)
class Mounts:
    """What one run may write and what it must not see.

    Attributes:
        writable: folders the run writes (cwd, grants, account, state, ...).
        hidden_dirs: folders replaced by an empty tmpfs.
        hidden_files: files replaced by /dev/null.
        reopen: hidden folders that may hold a writable bind (the accounts
            root holds the run's own account).
    """

    writable: tuple[Path, ...]
    hidden_dirs: tuple[Path, ...]
    hidden_files: tuple[Path, ...]
    reopen: tuple[Path, ...] = ()


def hidden_paths(home: Path, accounts_root: Path) -> tuple[tuple, tuple]:
    """(dirs, files) every sandboxed run loses: credentials, front-end
    stores (the gate policy's own list) and every OpenCode account."""
    dirs = [home / d for d in HIDDEN_DIRS]
    dirs += [home / d for d in FRONT_END_STORES.values()]
    dirs.append(accounts_root)
    return tuple(dirs), tuple(home / f for f in HIDDEN_FILES)


def _inside(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def sandbox_argv(mounts: Mounts) -> list[str]:
    """The bwrap prefix; the opencode argv follows it.

    Raises:
        ValueError: a writable folder is missing, or lies inside a hidden
            folder other than one listed in `reopen`.
    """
    argv = [BWRAP, "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc"]
    argv += ["--tmpfs", "/tmp", *closed_doors()]
    for folder in mounts.hidden_dirs:
        if folder.is_dir():
            argv += ["--tmpfs", str(folder)]
    for file in mounts.hidden_files:
        if file.exists():
            argv += ["--ro-bind", "/dev/null", str(file)]
    for folder in _unique(mounts.writable):
        if not folder.exists():
            raise ValueError(f"writable folder {folder} does not exist")
        blocked = [
            h
            for h in (*mounts.hidden_dirs, *mounts.hidden_files)
            if _inside(folder, h) or _inside(h, folder)
        ]
        allowed = [h for h in blocked if any(_inside(folder, r) for r in mounts.reopen)]
        if [h for h in blocked if h not in allowed]:
            raise ValueError(f"writable folder {folder} would expose {blocked[0]}")
        argv += ["--bind", str(folder), str(folder)]
    return argv + ["--unshare-pid", "--die-with-parent", "--new-session", "--"]


# A read-only root still lets a command connect to a socket, and whatever
# answers runs outside the box: the user's systemd, the Docker daemon (both
# under /run), and on WSL the Windows interop and drives (/run, /mnt).
ESCAPE_DIRS = (Path("/run"), Path("/mnt"))
# Variables that point a program at one of those doors.
ESCAPE_ENV = (
    "DBUS_SESSION_BUS_ADDRESS",
    "XDG_RUNTIME_DIR",
    "DOCKER_HOST",
    "SSH_AUTH_SOCK",
    "WSL_INTEROP",
)


def closed_doors(resolv: Path = Path("/etc/resolv.conf")) -> list[str]:
    """bwrap arguments that close ESCAPE_DIRS, keeping name resolution."""
    argv: list[str] = []
    for folder in ESCAPE_DIRS:
        if folder.is_dir():
            argv += ["--tmpfs", str(folder)]
    target = resolv.resolve()
    if target.is_file() and any(d in target.parents for d in ESCAPE_DIRS):
        argv += ["--ro-bind", str(target), str(target)]
    return argv


def _unique(paths: Iterable[Path]) -> list[Path]:
    seen, out = set(), []
    for p in paths:
        p = Path(p).expanduser().resolve()
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


@cache
def available() -> str | None:
    """None when bwrap runs here, else the reason it does not. Cached per
    process: one probe, not one per run."""
    binary = shutil.which(BWRAP)
    if binary is None:
        return "bwrap is not on the PATH"
    try:
        done = subprocess.run(
            [binary, "--ro-bind", "/", "/", "--unshare-pid", "true"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"bwrap probe failed: {exc}"
    if done.returncode != 0:
        return f"bwrap probe failed: {done.stderr.strip()[:200]}"
    return None


# --[ session commands ]-------------------------------------------------------
#
# The box of one shell command in an interactive session (est-11 D1, D2). The
# session's recorded folder and org decide it, never the command's folder.
# Order matters: every org is hidden, the session's own is put back, writable
# folders go on top, and the hides of credentials and secret files go last so
# no earlier bind can bring them back.

# The hidden folders an approved command gets back.
LOGIN_DIRS = (".ssh", ".config/gh")
# The file names the gate's secrets guard refuses in a command's text.
SECRET_FILE_RE = re.compile(
    r"^(\.env(\.(?!(example|sample|template)$)[\w-]+)?"
    r"|id_(rsa|ecdsa|ed25519)"
    r"|.*[\w-]\.(pem|key|p12|pfx))$"
)
# Installed dependencies carry public certificates that tools need.
UNSCANNED_DIRS = frozenset({".git", "node_modules", ".venv", "venv", "__pycache__"})


@dataclass(frozen=True)
class SessionBox:
    """What one session command sees.

    Attributes:
        repo_root: the folder that holds every org; hidden as a whole.
        visible: read-only folders or files: the org's own, and shared ones.
        writable: the session's folder, its git folder and its grants.
        hidden_dirs: credential stores, engine state, other orgs' folders
            nested inside a visible one.
        hidden_files: credential files and repo secret files.
        cwd: where the command starts.
    """

    repo_root: Path
    visible: tuple[Path, ...]
    writable: tuple[Path, ...]
    hidden_dirs: tuple[Path, ...]
    hidden_files: tuple[Path, ...]
    cwd: Path
    tmp: Path | None = None
    frozen: tuple[Path, ...] = ()
    revealed: tuple[Path, ...] = ()


# A repo's OpenCode config can run a local MCP server: commands only read it.
REPO_CONFIG = ("opencode.json", "opencode.jsonc", ".opencode")
# What other orgs' work leaves in the home: transcripts, memory, history.
PRIVATE_DIRS = (".engram", ".codex")
PRIVATE_FILES = (".bash_history", ".zsh_history", ".python_history")
# The same, inside each Claude login's folder.
CLAUDE_PRIVATE = ("projects", "todos", "shell-snapshots", "file-history", "plans")
CLAUDE_PRIVATE_FILES = (".credentials.json", "history.jsonl")


def private_paths(home: Path, claude_dirs: Iterable[Path]) -> tuple[list, list]:
    """(dirs, files) no session command may see: they cross orgs."""
    dirs = [home / d for d in PRIVATE_DIRS]
    files = [home / f for f in PRIVATE_FILES]
    for login in claude_dirs:
        dirs += [login / d for d in CLAUDE_PRIVATE]
        files += [login / f for f in CLAUDE_PRIVATE_FILES]
    return dirs, files


def secret_files(folders: Iterable[Path]) -> list[Path]:
    """Files under `folders` whose name marks them secret, links resolved."""
    found = []
    for folder in folders:
        for current, dirs, files in os.walk(folder):
            dirs[:] = [d for d in dirs if d not in UNSCANNED_DIRS]
            found += [Path(current) / f for f in files if SECRET_FILE_RE.match(f)]
    return [p.resolve() for p in found if p.is_file()]


def session_box(
    *,
    folder: Path,
    org_folders: Iterable[Path],
    repo_root: Path,
    home: Path,
    hidden: Iterable[Path],
    git_dir: Path | None = None,
    grants: Iterable[Path] = (),
    shared: Iterable[Path] = (),
    foreign: Iterable[Path] = (),
    secrets: Iterable[Path] = (),
    cwd: Path | None = None,
    approved: bool = False,
    tmp: Path | None = None,
    revealed: Iterable[Path] = (),
) -> SessionBox:
    """Plan the box of one command.

    Args:
        folder: the session's recorded folder.
        org_folders: the folders of the session's org.
        repo_root: the folder that holds every org.
        home: the operator's home.
        hidden: folders no command sees (accounts, engine state).
        git_dir: the repo's common git folder (a worktree's lies elsewhere).
        grants: folders the operator granted the agent.
        shared: read-only paths every org may read.
        foreign: other orgs' folders that lie inside one of `org_folders`.
        secrets: secret files found in what the command sees.
        cwd: the folder the command asked for.
        approved: the operator released this exact command; it gets logins.
        tmp: the session's own folder, mounted as /tmp.
        revealed: files inside a hidden folder that this box does see.

    Raises:
        ValueError: the folder is not the org's, the git folder is not
            either, or a writable folder would expose a hidden one.
    """
    repo_root = repo_root.resolve()
    folder = folder.resolve()
    own = _unique(org_folders)
    if _inside(repo_root, folder) or not any(_inside(folder, o) for o in own):
        raise ValueError(f"{folder} is not a folder of the session's org")
    if git_dir is not None and not any(_inside(git_dir.resolve(), o) for o in own):
        raise ValueError(f"git folder {git_dir} lies outside the session's org")
    back = LOGIN_DIRS if approved else ()
    closed = [home / d for d in HIDDEN_DIRS if d not in back]
    closed += [home / d for d in FRONT_END_STORES.values()]
    closed += list(hidden)
    files = [] if approved else [home / f for f in HIDDEN_FILES]
    writable = _unique([folder, *([git_dir] if git_dir else []), *grants])
    for target in writable:
        for store in closed:
            if _inside(target, store.resolve()) or _inside(store.resolve(), target):
                raise ValueError(f"writable folder {target} would expose {store}")
    visible = _unique([*own, *shared])
    here = (cwd or folder).resolve()
    if not any(_inside(here, p) for p in (*visible, *writable)):
        here = folder
    return SessionBox(
        repo_root=repo_root,
        visible=tuple(visible),
        writable=tuple(writable),
        hidden_dirs=(*closed, *_unique(foreign)),
        hidden_files=(*files, *_unique(secrets)),
        cwd=here,
        tmp=tmp,
        revealed=tuple(revealed),
        frozen=tuple(
            f / name for f in writable for name in REPO_CONFIG if (f / name).exists()
        ),
    )


def session_argv(box: SessionBox) -> list[str]:
    """The bwrap prefix of a session command; the shell argv follows it.

    Raises:
        ValueError: a folder to bind is missing.
    """
    argv = [BWRAP, "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc"]
    argv += ["--bind", str(box.tmp), "/tmp"] if box.tmp else ["--tmpfs", "/tmp"]
    argv += [*closed_doors(), "--tmpfs", str(box.repo_root)]
    for flag, paths in (("--ro-bind", box.visible), ("--bind", box.writable)):
        for path in paths:
            if not path.exists():
                raise ValueError(f"folder {path} does not exist")
            argv += [flag, str(path), str(path)]
    for path in box.frozen:
        argv += ["--ro-bind", str(path), str(path)]
    for folder in box.hidden_dirs:
        if folder.is_dir():
            argv += ["--tmpfs", str(folder)]
    for file in box.hidden_files:
        # Masking a file inside a hidden folder would create it there, empty,
        # and give its name away.
        if file.is_file() and not any(_inside(file, d) for d in box.hidden_dirs):
            argv += ["--ro-bind", "/dev/null", str(file)]
    for file in box.revealed:
        if file.is_file():
            argv += ["--ro-bind", str(file), str(file)]
    if box.tmp:
        # Also at its own path, so a file a tool wrote is there for a command.
        argv += ["--bind", str(box.tmp), str(box.tmp)]
    argv += ["--chdir", str(box.cwd), "--unshare-pid", "--die-with-parent"]
    return [*argv, "--new-session", "--"]


def outer_argv(home: Path) -> list[str]:
    """The bwrap prefix of the OpenCode process itself (est-11 D2).

    Hides only what no part of the process and no approved command needs.
    """
    argv = [BWRAP, "--dev-bind", "/", "/", "--die-with-parent"]
    store = home / HIDDEN_DIRS[0]
    if store.is_dir():
        argv += ["--tmpfs", str(store)]
    return [*argv, "--"]
