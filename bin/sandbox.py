# ----------------------------------------------------------------------------
#  FILE     sandbox.py
#  PURPOSE  The bubblewrap prefix a headless OpenCode run starts under.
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
"""Build the bwrap argv prefix for one sandboxed run."""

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
    argv += ["--tmpfs", "/tmp"]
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
