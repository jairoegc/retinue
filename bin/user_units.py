# ----------------------------------------------------------------------------
#  FILE     user_units.py
#  PURPOSE  Write the engine's systemd user units and enable them.
#  PART OF  retinue
#  CREATED  2026-12-30
# ----------------------------------------------------------------------------
"""Install systemd user units; idempotent."""

import subprocess
from pathlib import Path

UNIT_DIR = Path.home() / ".config/systemd/user"


def write_if_changed(path: Path, text: str) -> bool:
    """Write a file unless its content already matches. True when written."""
    if path.exists() and path.read_text() == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return True


def install(files: dict, enable: list, unit_dir: Path = UNIT_DIR, run=None) -> dict:
    """Write `files` (name -> text), then enable and start the `enable` units.

    Returns:
        Which files changed, by name.
    """
    run = run or subprocess.run
    changed = {n: write_if_changed(unit_dir / n, t) for n, t in files.items()}
    run(["systemctl", "--user", "daemon-reload"], check=False)
    # --no-block: a terminal that hangs on the install teaches the operator to
    # avoid the tool.
    run(["systemctl", "--user", "enable", "--now", "--no-block", *enable], check=False)
    return changed
