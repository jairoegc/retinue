# ----------------------------------------------------------------------------
#  FILE     migrate_gate_hooks.py
#  PURPOSE  Point Claude Code hook commands at the standalone gate, or back.
#  PART OF  retinue
#  CREATED  2026-11-30
# ----------------------------------------------------------------------------
#  WHY      gate-standalone 6.2: agent repos' settings name the engine's
#           gate/. `apply` rewrites them to the gate checkout (gate_pin), and
#           the two engine hooks that lived there (persona, session context)
#           to the engine's hooks/. `revert` points the guards back at the
#           engine's gate/ copy and leaves hooks/ alone: the old gate/
#           persona and session_context forwarders no longer exist.
#  READ     A text rewrite of the command strings only, so formatting and
#           every other key stay byte for byte. Paths are written the way
#           the settings already write them: `$HOME/...` when under home.
#  GOTCHA   Run from the engine checkout the settings name (dev), never a
#           worktree: the engine path comes from this file's location.
# ----------------------------------------------------------------------------
"""Rewrite the gate's hook paths in Claude Code settings.

Usage:
    python3 bin/migrate_gate_hooks.py apply  [--dry-run] [ROOT or FILE ...]
    python3 bin/migrate_gate_hooks.py revert [--dry-run] [ROOT or FILE ...]

ROOT defaults to ~/repo: every .claude/settings.json and
.claude/settings.local.json below it.
"""

import os
import re
import sys
import tempfile
from pathlib import Path

import gate_pin

ENGINE_DIR = Path(__file__).resolve().parent.parent
# Engine hooks that sat in gate/ as forwarders until this cutover.
ENGINE_HOOKS = ("persona", "session_context")
SETTINGS_NAMES = ("settings.json", "settings.local.json")
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv"}


def shown(path: Path, home: Path) -> str:
    """`$HOME/x` for a path under home, else the absolute path."""
    try:
        return "$HOME/" + str(path.relative_to(home))
    except ValueError:
        return str(path)


def rules(
    engine_dir: Path = ENGINE_DIR,
    gate_dir: Path | None = None,
    home: Path | None = None,
) -> list:
    """(pattern, replacement) pairs for `apply`; names are hook files."""
    home = home or Path.home()
    gate_dir = gate_dir or gate_pin.gate_dir(engine_dir=engine_dir)
    old = re.escape(shown(engine_dir / "gate", home))
    new_gate = shown(gate_dir / "gate", home)
    new_hooks = shown(engine_dir / "hooks", home)
    hooks = "|".join(ENGINE_HOOKS)
    return [
        (re.compile(old + rf"/({hooks})\.py\b"), new_hooks + r"/\1.py"),
        (re.compile(old + r"/(\w+)\.py\b"), new_gate + r"/\1.py"),
    ]


def reverse_rules(
    engine_dir: Path = ENGINE_DIR,
    gate_dir: Path | None = None,
    home: Path | None = None,
) -> list:
    """(pattern, replacement) pairs for `revert`: guards back to the engine's
    gate/ copy. The engine hooks stay in hooks/: their old gate/ forwarders
    were deleted (engine 265e39b), so pointing back there would break them."""
    home = home or Path.home()
    gate_dir = gate_dir or gate_pin.gate_dir(engine_dir=engine_dir)
    old_gate = shown(engine_dir / "gate", home)
    return [
        (re.compile(re.escape(shown(gate_dir / "gate", home)) + r"/(\w+)\.py\b"), old_gate + r"/\1.py"),
    ]  # fmt: skip


def rewrite(text: str, pairs: list) -> tuple:
    """(new text, number of paths changed)."""
    total = 0
    for pattern, replacement in pairs:
        text, count = pattern.subn(replacement, text)
        total += count
    return text, total


def settings_files(targets: list) -> list:
    found = []
    for target in targets:
        if target.is_file():
            found.append(target)
            continue
        for folder, dirs, files in os.walk(target):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            if Path(folder).name == ".claude":
                found += [Path(folder) / n for n in SETTINGS_NAMES if n in files]
    return sorted(set(found))


def write_atomic(path: Path, text: str) -> None:
    mode = path.stat().st_mode & 0o7777
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".settings-")
    with os.fdopen(fd, "w") as handle:
        handle.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def migrate(targets: list, pairs: list, dry_run: bool = False, out=print) -> int:
    """Rewrite every settings file under targets; the number of files changed."""
    changed = 0
    for path in settings_files(targets):
        text = path.read_text()
        new, count = rewrite(text, pairs)
        if not count or new == text:
            continue
        changed += 1
        out(f"{'would rewrite' if dry_run else 'rewrote'} {count} path(s): {path}")
        if not dry_run:
            write_atomic(path, new)
    out(f"{changed} file(s) {'to change' if dry_run else 'changed'}")
    return changed


def main(argv: list) -> int:
    args = argv[1:]
    if not args or args[0] not in ("apply", "revert"):
        print(__doc__, file=sys.stderr)
        return 2
    action, rest = args[0], args[1:]
    dry_run = "--dry-run" in rest
    targets = [Path(a).expanduser() for a in rest if a != "--dry-run"]
    targets = targets or [Path.home() / "repo"]
    if action == "apply" and not (gate_pin.gate_dir() / "gate" / "common.py").exists():
        print(
            f"no gate checkout at {gate_pin.gate_dir()}: nothing to point at",
            file=sys.stderr,
        )
        return 1
    pairs = rules() if action == "apply" else reverse_rules()
    migrate(targets, pairs, dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
