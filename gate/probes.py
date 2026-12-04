# ----------------------------------------------------------------------------
#  FILE     probes.py
#  PURPOSE  Each harness's last probe, and whether it counts as gated now.
#  PART OF  retinue (gate)
#  CREATED  2026-11-29
# ----------------------------------------------------------------------------
#  WHY      gate-standalone 5.2: status reports a harness as gated only after
#           its probe was denied on the installed version. A probe on another
#           version, a failed one, or none at all reads as ungated.
#  READ     One JSON file in the gate's state dir, one entry per harness:
#           version, gated, reason, at. Written by claude_probe (through
#           gate_cli probe claude) and by the engine's OpenCode canary.
#  GOTCHA   A record is a report, not a proof: any local process could write
#           it. Status says when it was taken and on which version.
#  GOTCHA   Stdlib only, system python3 (3.10).
# ----------------------------------------------------------------------------
"""The gate's probe records, per harness."""

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from common import GATE_STATE_DIR

PROBES_FILE = GATE_STATE_DIR / "probes.json"

# Harness -> the binary its probe drives. Only harnesses with an adapter.
HARNESSES = {"claude": "claude", "opencode": "opencode"}


def installed_version(harness: str, which=shutil.which) -> str | None:
    """The version on PATH, "" when it won't say, None when not installed."""
    binary = which(HARNESSES[harness])
    if binary is None:
        return None
    try:
        out = subprocess.run(
            [binary, "--version"],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return parse_version(out.stdout) if out.returncode == 0 else ""


def parse_version(text: str) -> str:
    """The first word that is a version: `2.1.3 (Claude Code)`, `opencode v2.2.7`."""
    for word in text.split():
        bare = word[1:] if word[:1] in "vV" else word
        if bare[:1].isdigit():
            return bare
    return ""


def read(path: Path | None = None) -> dict:
    path = path or PROBES_FILE
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def record(
    harness: str, version: str, gated: bool, reason: str, path: Path | None = None
) -> None:
    """Replace one harness's entry; atomic rename, never a partial file."""
    path = path or PROBES_FILE
    data = read(path)
    data[harness] = {
        "version": version,
        "gated": gated,
        "reason": reason,
        "at": int(time.time()),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".probes-")
    with os.fdopen(fd, "w") as handle:
        json.dump(data, handle, indent=2)
    os.replace(tmp, path)


def verdict(entry: dict | None, installed: str | None) -> tuple[bool, str]:
    """(gated, one line) for a harness from its record and installed version."""
    if installed is None:
        return False, "not installed"
    shown = installed or "unknown version"
    if not entry:
        return False, f"ungated: {shown} was never probed"
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(entry.get("at", 0)))
    if entry.get("version") != installed or not installed:
        return (
            False,
            f"ungated: last probe ran on {entry.get('version') or 'unknown'}, installed is {shown}",
        )
    if not entry.get("gated"):
        return (
            False,
            f"ungated on {shown}: {entry.get('reason', 'probe not denied')} ({when})",
        )
    return True, f"gated on {shown}, probe denied {when}"


def report(path: Path | None = None, version_of=None) -> list:
    """One (harness, gated, line) per known harness."""
    version_of = version_of or installed_version
    data = read(path)
    rows = []
    for harness in HARNESSES:
        gated, line = verdict(data.get(harness), version_of(harness))
        rows.append((harness, gated, line))
    return rows
