# ----------------------------------------------------------------------------
#  FILE     install.py
#  PURPOSE  Install one tagged release of a product as a read-only copy.
#  PART OF  retinue
#  CREATED  2026-12-17
# ----------------------------------------------------------------------------
#  WHY      engine-release-install D1: the live system runs a copy of a tag,
#           never a working tree, so an edit in a checkout can't reach the
#           live guards by accident. Installing never adopts: `current`
#           and release.json are adopt.py's.
#  READ     <opt>/<product>/<version>/ holds `git archive <tag>` of the
#           source repo plus INSTALL.json (what, from where, when). Files
#           and folders are made read-only. Built in a .partial folder and
#           renamed in, so a failed install leaves nothing behind.
#  GOTCHA   --sync runs `uv sync --frozen --no-dev` in the final folder (a
#           venv holds absolute paths, so it can't be built elsewhere and
#           moved). The products are stdlib-only today, so it is off by
#           default (design D5).
# ----------------------------------------------------------------------------
"""Install a tagged release of a product as a read-only copy.

Usage:
    python3 bin/install.py <product> <tag> [--source DIR] [--opt DIR] [--sync]

    product: engine, gate, pets or cast. tag: v<version>, e.g. v0.3.4.
    The source repo defaults to release.json's `source`, else the folder
    beside this engine. Nothing is adopted: run adopt.py for that.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import release

ENGINE_DIR = Path(__file__).resolve().parent.parent
MARKER = "INSTALL.json"
TAG = re.compile(r"^v(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)$")

Run = Callable[..., subprocess.CompletedProcess]


class InstallError(RuntimeError):
    """The install was refused or failed; nothing was left behind."""


def _git(source: Path, *args: str, run: Run = subprocess.run, **kw):
    return run(
        ["git", "-C", str(source), *args], check=False, capture_output=True, **kw
    )


def tag_commit(source: Path, tag: str, run: Run = subprocess.run) -> str:
    """The commit a tag points at; refuses anything that isn't a tag."""
    done = _git(source, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}", run=run, text=True)  # fmt: skip
    if done.returncode != 0 or not done.stdout.strip():
        raise InstallError(f"{tag} is not a tag in {source}")
    return done.stdout.strip()


def make_read_only(root: Path) -> None:
    """Drop every write bit, files first, the root last."""
    for folder, dirs, files in os.walk(root, topdown=False):
        for name in files:
            path = Path(folder) / name
            if not path.is_symlink():
                path.chmod(path.stat().st_mode & ~0o222)
        for name in dirs:
            path = Path(folder) / name
            if not path.is_symlink():
                path.chmod(path.stat().st_mode & ~0o222)
    root.chmod(root.stat().st_mode & ~0o222)


def remove_tree(root: Path) -> None:
    """Remove a (possibly read-only) install folder."""

    def writable(func, path, _exc):
        parent = Path(path).parent
        parent.chmod(parent.stat().st_mode | stat.S_IWUSR)
        Path(path).chmod(Path(path).stat().st_mode | stat.S_IWUSR)
        func(path)

    if root.exists():
        os.chmod(root, root.stat().st_mode | stat.S_IWUSR)
        shutil.rmtree(root, onerror=writable)


def install(
    name: str,
    tag: str,
    source: Path,
    opt: Path,
    sync: bool = False,
    run: Run = subprocess.run,
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> Path:
    """Install `tag` of product `name` from `source` under `opt`.

    Returns:
        The new version folder.

    Raises:
        InstallError: unknown product, bad or missing tag, version already
            installed, or archive/sync failure (cleaned up).
    """
    if name not in release.PRODUCTS:
        raise InstallError(f"unknown product {name!r}; known: {', '.join(release.PRODUCTS)}")  # fmt: skip
    match = TAG.match(tag)
    if not match:
        raise InstallError(f"{tag!r} is not a release tag (v<major>.<minor>.<patch>)")
    version = match.group(1)
    commit = tag_commit(source, tag, run)
    dest = opt / name / version
    if dest.exists():
        raise InstallError(f"{name} {version} is already installed at {dest}")
    partial = opt / name / f".{version}.partial"
    remove_tree(partial)
    partial.mkdir(parents=True)
    try:
        archive = _git(source, "archive", "--format=tar", commit, run=run)
        if archive.returncode != 0:
            raise InstallError(f"git archive {tag} failed: {archive.stderr.decode(errors='replace').strip()}")  # fmt: skip
        untar = run(
            ["tar", "-x", "-C", str(partial)],
            input=archive.stdout, check=False, capture_output=True,
        )  # fmt: skip
        if untar.returncode != 0:
            raise InstallError(f"unpacking {tag} failed: {untar.stderr.decode(errors='replace').strip()}")  # fmt: skip
        marker = {
            "product": name,
            "version": version,
            "tag": tag,
            "commit": commit,
            "source": str(source),
            "installed": now().isoformat(timespec="seconds"),
        }
        (partial / MARKER).write_text(json.dumps(marker, indent=2) + "\n")
        partial.rename(dest)
    except BaseException:
        remove_tree(partial)
        raise
    try:
        if sync:
            done = run(
                ["uv", "sync", "--frozen", "--no-dev", "--project", str(dest)],
                check=False, capture_output=True, text=True,
            )  # fmt: skip
            if done.returncode != 0:
                raise InstallError(f"uv sync failed: {done.stderr.strip()}")
        make_read_only(dest)
    except BaseException:
        remove_tree(dest)
        raise
    return dest


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("product", choices=sorted(release.PRODUCTS))
    parser.add_argument("tag")
    parser.add_argument("--source", type=Path)
    parser.add_argument("--opt", type=Path)
    parser.add_argument("--sync", action="store_true")
    args = parser.parse_args(argv)
    try:
        data = release.read()
    except release.ReleaseError as exc:
        print(f"install: {exc}", file=sys.stderr)
        return 1
    source = (args.source or release.source_dir(args.product, data, ENGINE_DIR)).expanduser()  # fmt: skip
    opt = (args.opt or release.opt_dir(data)).expanduser()
    try:
        dest = install(args.product, args.tag, source, opt, sync=args.sync)
    except InstallError as exc:
        print(f"install: {exc}", file=sys.stderr)
        return 1
    print(f"installed {args.product} {args.tag} at {dest} (not adopted)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
