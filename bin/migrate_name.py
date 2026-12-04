#!/usr/bin/env python3
# ----------------------------------------------------------------------------
#  FILE     migrate_name.py
#  PURPOSE  Move this machine from an old product name to bin/product.py's.
#  PART OF  retinue
#  CREATED  2026-11-21
# ----------------------------------------------------------------------------
#  WHY      A rename changes identifiers the engine does not own once written:
#           systemd user units, the config/state/data folders, env names in
#           unit and env files, plugin tool ids in config and agent text, and
#           the instance's delegated-run marker. The engine is renamed by one
#           commit; this does the machine side, from a saved plan, reversibly.
#  READ     plan writes the plan and changes nothing. apply runs it, reverse
#           undoes it from the same saved plan. The old name is an argument
#           (--from): no alias for it lives in this code.
#  GOTCHA   apply and reverse stop the units, the OpenCode server among them:
#           run them from a plain terminal, never from a session the server
#           hosts (stopping it would kill this process half way). Refused when
#           the process runs inside one of the units it is about to stop.
#  GOTCHA   Imports nothing that loads the instance: before apply only the
#           old pointer exists. The plan records the instance's real path.
#  GOTCHA   Paths to the engine checkout keep their folder name: only
#           identifiers are rewritten (env prefix, tool ids, unit names, the
#           three XDG folders, the server account folder).
# ----------------------------------------------------------------------------
"""Migrate this machine to the product name in bin/product.py.

Usage:
    python3 bin/migrate_name.py plan --from OLD
    python3 bin/migrate_name.py apply --from OLD
    python3 bin/migrate_name.py reverse --from OLD
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import onboarding
import product

SYSTEMD_DIR = Path.home() / ".config/systemd/user"


class MigrationError(Exception):
    """The plan cannot be made or run."""


# --[ 1. text ]---------------------------------------------------------------


def rewrite(text: str, old: str, new: str) -> str:
    """Rewrite the name-carrying identifiers in `text`, nothing else."""
    tools = "|".join(product.TOOLS)
    subs = [
        (rf"\b{old.upper()}_(?=[A-Z])", f"{new.upper()}_"),
        (rf"\b{old}_({tools})\b", rf"{new}_\1"),
        (rf"\.config/{old}\b", f".config/{new}"),
        (rf"\.local/state/{old}\b", f".local/state/{new}"),
        (rf"\.local/share/{old}\b", f".local/share/{new}"),
        (rf"\bserver-{old}\b", f"server-{new}"),
        (rf"\b{old}-(?=[\w@.-]*\.(?:service|timer)\b)", f"{new}-"),
        (rf"\b{old}-(rules|inbox|gate|run|job)\b", rf"{new}-\1"),
        (rf"(?m)^Description={old}\b", f"Description={new}"),
    ]
    for pattern, repl in subs:
        text = re.sub(pattern, repl, text)
    return text


# --[ 2. plan ]---------------------------------------------------------------


def xdg_moves(home: Path, old: str, new: str) -> list:
    moves = []
    for base in (".config", ".local/state", ".local/share"):
        src, dst = home / base / old, home / base / new
        if src.exists():
            moves.append([str(src), str(dst)])
    return moves


def text_files(home: Path, instance_home: Path, roster: dict, old: str) -> list:
    """Text files that may carry an identifier: the server account's config
    and env, the instance's own text, every roster agent's instructions."""
    found = []
    server = home / ".local/share" / old / "opencode" / f"server-{old}"
    for rel in ("server.env", "config/opencode.json"):
        found.append(server / rel)
    for name in ("instance.json", "CLAUDE.md", "AGENTS.md"):
        found.append(instance_home / name)
    found += sorted((instance_home / "prompts").glob("*.txt"))
    for agent in (roster.get("agents") or {}).values():
        if agent.get("home"):
            agent_home = Path(agent["home"]).expanduser()
            found += [agent_home / "CLAUDE.md", agent_home / "AGENTS.md"]
    return [str(p) for p in dict.fromkeys(found) if p.is_file()]


def instance_of(home: Path, name: str) -> Path:
    pointer = home / ".config" / name / "instance"
    if not pointer.exists():
        raise MigrationError(f"no instance pointer at {pointer}")
    return pointer.resolve()


def make_plan(home: Path, old: str) -> dict:
    new = product.NAME
    if old == new:
        raise MigrationError(f"--from {old} is already the product name")
    instance_home = instance_of(home, old)
    roster = json.loads((instance_home / "roster.json").read_text())
    units = (
        sorted(p.name for p in SYSTEMD_DIR.glob(f"{old}-*"))
        if SYSTEMD_DIR.is_dir()
        else []
    )
    files = [f for f in text_files(home, instance_home, roster, old)
             if rewrite(Path(f).read_text(), old, new) != Path(f).read_text()]  # fmt: skip
    data = json.loads((instance_home / "instance.json").read_text())
    return {
        "old": old,
        "new": new,
        "instance": str(instance_home),
        "units": units,
        "moves": xdg_moves(home, old, new),
        "server_account": [f"server-{old}", f"server-{new}"],
        "files": files,
        "onboarding": onboarding.migrate(data),
    }


def plan_path(name: str, old: str) -> Path:
    # Kept under the state folder of `name`: before apply that is the old
    # one, after it the new one, which is where reverse looks.
    return Path.home() / ".local/state" / name / "migrations" / f"name-from-{old}.json"


# --[ 3. run ]----------------------------------------------------------------

Runner = Callable[[list], subprocess.CompletedProcess]


def systemctl(args: list) -> subprocess.CompletedProcess:
    return subprocess.run(["systemctl", "--user", *args], capture_output=True,
                          text=True, check=False)  # fmt: skip


def inside_units(units: list, cgroup: Path = Path("/proc/self/cgroup")) -> str | None:
    try:
        text = cgroup.read_text()
    except OSError:
        return None
    return next((u for u in units if u.endswith(".service") and u in text), None)


def swap_units(units: list, src: str, dst: str, run: Runner) -> list:
    """Stop the `src` units, write them as `dst` units, start what ran."""
    state = {}
    for unit in units:
        if (SYSTEMD_DIR / unit).is_dir():
            state[unit] = {"enabled": False, "active": False}
            continue
        state[unit] = {
            "enabled": run(["is-enabled", unit]).stdout.strip() == "enabled",
            "active": run(["is-active", unit]).stdout.strip() == "active",
        }
    for unit in units:
        if state[unit]["active"]:
            run(["stop", unit])
        if state[unit]["enabled"]:
            run(["disable", unit])
    renamed = []
    for unit in units:
        path = SYSTEMD_DIR / unit
        target = SYSTEMD_DIR / (dst + unit[len(src) :])
        if path.is_dir():  # a drop-in folder: its files keep their names
            for conf in path.iterdir():
                conf.write_text(rewrite(conf.read_text(), src, dst))
            move(path, target)
        else:
            target.write_text(rewrite(path.read_text(), src, dst))
            path.unlink()
        renamed.append(target.name)
    run(["daemon-reload"])
    for unit, target in zip(units, renamed):
        if state[unit]["enabled"]:
            run(["enable", target])
    for unit, target in zip(units, renamed):
        if state[unit]["active"] and not target.endswith("@.service"):
            run(["start", target])
    return renamed


def move(src: Path, dst: Path) -> None:
    if dst.exists():
        raise MigrationError(f"{dst} already exists; move it aside first")
    dst.parent.mkdir(parents=True, exist_ok=True)
    src.rename(dst)


def execute(plan: dict, run: Runner, reverse: bool = False) -> list:
    src, dst = (plan["new"], plan["old"]) if reverse else (plan["old"], plan["new"])
    # The units as they are named now: the plan lists them by the old name.
    units = [src + u[len(plan["old"]) :] for u in plan["units"]]
    done = []
    blocking = inside_units(units)
    if blocking:
        raise MigrationError(
            f"this process runs inside {blocking}, which the migration stops; "
            "run it from a plain terminal"
        )
    renamed = swap_units(units, src, dst, run)
    done += [f"unit {a} -> {b}" for a, b in zip(units, renamed)]
    moves = [list(reversed(m)) for m in plan["moves"]] if reverse else plan["moves"]
    # Paths of the files, as they will read once the folders have moved.
    for a, b in moves:
        move(Path(a), Path(b))
        done.append(f"moved {a} -> {b}")
    accounts = Path.home() / ".local/share" / dst / "opencode"
    a, b = reversed(plan["server_account"]) if reverse else plan["server_account"]
    if (accounts / a).exists():
        move(accounts / a, accounts / b)
        done.append(f"moved {accounts / a} -> {accounts / b}")
    for name in plan["files"]:
        path = Path(rewrite(name, src, dst))
        if path.is_file():
            path.write_text(rewrite(path.read_text(), src, dst))
            done.append(f"rewrote {path}")
    if plan["onboarding"]:
        path = Path(plan["instance"]) / "instance.json"
        data = json.loads(path.read_text())
        if onboarding.migrate(data, reverse=reverse):
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
            done.append(f"onboarding records {'restored' if reverse else 'migrated'}")
    return done


# --[ 4. entry ]--------------------------------------------------------------


def main(argv: list, run: Runner = systemctl) -> int:
    parser = argparse.ArgumentParser(prog="migrate_name.py")
    parser.add_argument("action", choices=("plan", "apply", "reverse"))
    parser.add_argument("--from", dest="old", required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "plan":
            plan = make_plan(Path.home(), args.old)
            path = plan_path(args.old, args.old)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(plan, indent=2) + "\n")
            sys.stdout.write(json.dumps(plan, indent=2) + f"\nplan saved: {path}\n")
            return 0
        name = args.old if args.action == "apply" else product.NAME
        path = plan_path(name, args.old)
        if not path.is_file():
            raise MigrationError(f"no saved plan at {path}; run plan first")
        plan = json.loads(path.read_text())
        for line in execute(plan, run, reverse=args.action == "reverse"):
            sys.stdout.write(line + "\n")
    except (MigrationError, OSError) as exc:
        sys.stderr.write(f"migrate_name: {exc}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
