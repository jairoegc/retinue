#!/usr/bin/env python3
# ----------------------------------------------------------------------------
#  FILE     migrate_state.py
#  PURPOSE  Move the instance's runtime state into the engine's state folder.
#  PART OF  retinue
#  CREATED  2026-12-01
# ----------------------------------------------------------------------------
#  WHY      Runtime state (sessions, spawned, delegations, schedule, dev
#           tasks, health, ledgers, brief runs, knowledge proposals) is
#           machine-local and does not belong in the instance repo. This
#           copies it into the state folder, verifies every byte, keeps the
#           originals as a backup in the instance and flips the marker that
#           bin/state_paths.py reads. Until the marker flips, nothing moves.
#  READ     plan is a dry run. run copies, verifies, backs up, flips the
#           marker and rewrites the gate policy. rollback copies the live
#           files back, clears them from the state folder and removes the
#           marker. status says where state lives and what is left over.
#  GOTCHA   The brief's preferences are configuration: they go to the
#           instance's brief/preferences.md, not to the state folder.
#  GOTCHA   The state folder already holds the engine's own files (the
#           mailbox, approvals, pending drafts, migrations, front-end ...).
#           Only the entries that came from the instance are ever touched;
#           a destination that exists with other content stops the run.
#  GOTCHA   Run it with the OpenCode server stopped, from a plain terminal:
#           a live session would keep writing the old paths it resolved at
#           import. `--allow-running` exists for tests only.
# ----------------------------------------------------------------------------
"""Move runtime state from the instance into the engine's state folder.

Usage:
    python3 bin/migrate_state.py plan
    python3 bin/migrate_state.py run [--allow-running]
    python3 bin/migrate_state.py rollback [--allow-running]
    python3 bin/migrate_state.py status
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import product
import state_paths

# Files that only keep an empty folder in git: never moved, never leftovers.
PLACEHOLDERS = {".gitkeep", ".keep", ".gitignore"}
# The state entries the instance held; rollback moves back only these (and
# whatever the marker records), never the engine's own files.
STATE_ENTRIES = (
    "sessions.json",
    "spawned.json",
    "delegations",
    "delegations.jsonl",
    "schedule.json",
    "devtasks.json",
    "health.json",
    "opencode-ledger",
    "opencode-ledger.jsonl",
    "checks",
    "knowledge-proposals",
)
# Top-level names in the state folder that belong to the engine itself: an
# instance file with one of these names is never moved over them.
ENGINE_ENTRIES = {"migrations", "approvals", "pending", "front-end"}
SERVER_UNIT = product.unit("opencode.service")


class MigrationError(Exception):
    """The migration cannot run as asked; the text says why."""


# --[ 1. plan ]---------------------------------------------------------------


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def backup_dir(home: Path) -> Path:
    return home / "migrations" / "backup" / state_paths.MIGRATION


def destination(home: Path, state: Path, rel: str) -> Path:
    if rel == state_paths.PREFERENCES_KEY:
        return home / state_paths.CONFIG_PREFERENCES
    return state / rel


def old_files(home: Path) -> list:
    """Every file under the old folder, relative, placeholders left out."""
    root = state_paths.old_root(home)
    if not root.is_dir():
        return []
    return sorted(
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file() and p.name not in PLACEHOLDERS
    )


def plan(home: Path, state: Path) -> list:
    """One item per file: rel, src, dest, backup, size, status.

    status is `new` (dest absent), `same` (dest holds the same bytes),
    `conflict` (dest holds other bytes, or the name is the engine's own)
    or `backup-conflict` (the backup already holds other bytes).
    """
    root = state_paths.old_root(home)
    items = []
    for rel in old_files(home):
        src = root / rel
        dest = destination(home, state, rel)
        backup = backup_dir(home) / rel
        engine_name = rel.split("/", 1)[0] in ENGINE_ENTRIES
        differs = dest.exists() and (not dest.is_file() or sha256(dest) != sha256(src))
        if engine_name or differs:
            status = "conflict"
        elif backup.exists() and sha256(backup) != sha256(src):
            status = "backup-conflict"
        else:
            status = "same" if dest.exists() else "new"
        items.append({
            "path": rel, "src": str(src), "dest": str(dest),
            "backup": str(backup), "size": src.stat().st_size, "status": status,
        })  # fmt: skip
    return items


def plan_lines(items: list, home: Path, state: Path) -> list:
    lines = [
        f"from {state_paths.old_root(home)}",
        f"to   {state} (preferences to {home / state_paths.CONFIG_PREFERENCES})",
        f"backup {backup_dir(home)}",
    ]
    for item in items:
        lines.append(
            f"  {item['status']:<8} {item['size']:>9}  {item['path']}  -> {item['dest']}"
        )
    total = sum(item["size"] for item in items)
    bad = [item for item in items if item["status"].endswith("conflict")]
    lines.append(f"{len(items)} files, {total} bytes, {len(bad)} conflicts")
    return lines


# --[ 2. guards ]-------------------------------------------------------------


def server_active(run=subprocess.run) -> bool | None:
    """True when the OpenCode server unit runs, None when it can't be told."""
    try:
        done = run(
            ["systemctl", "--user", "is-active", SERVER_UNIT],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
    except OSError:
        return None
    return done.stdout.strip() in ("active", "activating", "reloading")


def check_server(allow_running: bool, run=subprocess.run) -> None:
    if allow_running:
        return
    active = server_active(run)
    if active is None:
        raise MigrationError(
            f"cannot tell whether {SERVER_UNIT} runs; stop it and retry"
        )
    if active:
        raise MigrationError(
            f"{SERVER_UNIT} is running: stop it from a plain terminal "
            f"(systemctl --user stop {SERVER_UNIT}), run this, then start it"
        )


# --[ 3. run ]----------------------------------------------------------------


def refresh_policy(home: Path) -> bool:
    # Late import: gate_policy loads the instance, which plan never needs.
    import gate_policy

    return gate_policy.refresh(home)


def run(
    home: Path, state: Path, allow_running: bool = False, run_cmd=subprocess.run
) -> list:
    """Move the state; returns the moved items. Idempotent once moved."""
    if state_paths.moved(state):
        return []
    check_server(allow_running, run_cmd)
    items = plan(home, state)
    bad = [i for i in items if i["status"].endswith("conflict")]
    if bad:
        raise MigrationError(
            "destination differs, nothing moved: "
            + ", ".join(f"{i['path']} ({i['status']})" for i in bad)
        )
    created = []
    try:
        for item in items:
            if item["status"] == "new":
                dest = Path(item["dest"])
                dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                shutil.copy2(item["src"], dest)
                created.append(dest)
        for item in items:
            src, dest = Path(item["src"]), Path(item["dest"])
            item["sha256"] = sha256(dest)
            if sha256(src) != item["sha256"]:
                raise MigrationError(f"{item['path']} changed during the copy")
        copied = sum(1 for i in items if Path(i["dest"]).is_file())
        if copied != len(items):
            raise MigrationError(f"copied {copied} of {len(items)} files")
    except BaseException:
        for dest in created:
            dest.unlink(missing_ok=True)
        raise
    # Verified: the originals go to the backup, then the marker flips.
    for item in items:
        backup = Path(item["backup"])
        backup.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        src = Path(item["src"])
        if backup.exists():  # same bytes, from an earlier interrupted run
            src.unlink()
        else:
            src.replace(backup)
    prune_empty(state_paths.old_root(home))
    record = {
        "migration": state_paths.MIGRATION,
        "state": state_paths.MOVED,
        "instance": str(home),
        "moved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "backup": str(backup_dir(home)),
        "files": [
            {k: item[k] for k in ("path", "dest", "size", "sha256")} for item in items
        ],
    }
    write_marker(state, record)
    refresh_policy(home)
    return items


def write_marker(state: Path, record: dict) -> None:
    path = state_paths.marker_path(state)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, indent=2) + "\n")
    tmp.replace(path)


def prune_empty(root: Path) -> None:
    """Remove empty folders under root, deepest first; root itself stays."""
    if not root.is_dir():
        return
    for folder in sorted((p for p in root.rglob("*") if p.is_dir()), reverse=True):
        try:
            folder.rmdir()
        except OSError:
            pass


# --[ 4. rollback ]-----------------------------------------------------------


def rollback(
    home: Path, state: Path, allow_running: bool = False, run_cmd=subprocess.run
) -> list:
    """Copy the live state back into the instance; returns the paths moved."""
    record = state_paths.read_marker(state)
    if record is None or record.get("state") != state_paths.MOVED:
        return []
    check_server(allow_running, run_cmd)
    old = state_paths.old_root(home)
    names = set(STATE_ENTRIES)
    names |= {f["path"].split("/", 1)[0] for f in record.get("files", [])}
    names -= ENGINE_ENTRIES
    moves = []
    for name in sorted(names):
        src = state / name
        if not src.exists():
            continue
        files = (
            [src] if src.is_file() else sorted(p for p in src.rglob("*") if p.is_file())
        )
        for path in files:
            rel = path.relative_to(state).as_posix()
            dest = old / rel
            if dest.exists() and sha256(dest) != sha256(path):
                raise MigrationError(f"{dest} exists with other content; nothing moved")
            moves.append((path, dest))
    for path, dest in moves:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
        if sha256(dest) != sha256(path):
            raise MigrationError(f"{dest} did not copy back intact")
    for path, _ in moves:
        path.unlink()
    for name in names:
        if (state / name).is_dir():
            prune_empty(state / name)
            try:
                (state / name).rmdir()
            except OSError:
                pass
    # The used backup is kept, renamed, so a later run starts clean.
    backup = backup_dir(home)
    if backup.exists():
        backup.replace(
            backup.with_name(f"{backup.name}.rolled-back-{int(time.time())}")
        )
    state_paths.marker_path(state).unlink()
    refresh_policy(home)
    return [str(dest) for _, dest in moves]


# --[ 5. status ]-------------------------------------------------------------


def leftovers(home: Path) -> list:
    """Files still under the old folder, placeholders left out."""
    return old_files(home)


def status_lines(home: Path, state: Path) -> list:
    record = state_paths.read_marker(state)
    lines = []
    if state_paths.moved(state):
        lines.append(f"moved on {record.get('moved_at')}: state lives in {state}")
        lines.append(f"marker {state_paths.marker_path(state)}")
    else:
        lines.append(f"not moved: state lives in {state_paths.old_root(home)}")
    backup = backup_dir(home)
    if backup.exists():
        count = sum(1 for p in backup.rglob("*") if p.is_file())
        lines.append(f"backup {backup}: {count} files (remove on the operator's word)")
    left = leftovers(home) if state_paths.moved(state) else []
    for rel in left:
        lines.append(f"leftover {state_paths.old_root(home) / rel}")
    prefs = home / state_paths.CONFIG_PREFERENCES
    lines.append(f"brief preferences: {state_paths.preferences_path(home, state)}"
                 + ("" if prefs.exists() else " (not yet in the instance)"))  # fmt: skip
    return lines


# --[ 6. command line ]-------------------------------------------------------


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("plan", "run", "rollback", "status"))
    parser.add_argument("--allow-running", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--instance", help="the instance repo (default: the pointer)")
    args = parser.parse_args(argv)
    import instance

    home = Path(args.instance).expanduser().resolve() if args.instance else (
        instance.resolve_pointer(instance.POINTER)
    )  # fmt: skip
    state = state_paths.default_state()
    try:
        if args.command == "plan":
            print("\n".join(plan_lines(plan(home, state), home, state)))
            if state_paths.moved(state):
                print("already moved: run does nothing")
        elif args.command == "run":
            if state_paths.moved(state):
                print("already moved; nothing to do")
                return 0
            items = run(home, state, args.allow_running)
            print(f"moved {len(items)} files; marker {state_paths.marker_path(state)}")
            print(f"originals kept in {backup_dir(home)}")
        elif args.command == "rollback":
            moved = rollback(home, state, args.allow_running)
            print(f"restored {len(moved)} files into {state_paths.old_root(home)}")
        else:
            print("\n".join(status_lines(home, state)))
    except MigrationError as exc:
        print(f"migrate_state: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
