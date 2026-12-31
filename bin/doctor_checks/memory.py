"""Doctor area `memory`: the local memory stores and their capture.

The stores are checked when the instance's `local_mcp` names `engram`: the
pinned binary answers, every org store under `<state>/memory/` is writable,
and cloud sync is off for each. Capture is checked when `memory.orgs` names
an org: it ran lately, the local model answered lately, and the notes per
agent. GOTCHA: items past their review date are not checked yet; Engram's
review queue is read with `mem_review`.
"""

import os
import sqlite3
import subprocess
import time
from pathlib import Path

import memory_capture
import memory_notes
import memory_save

from .core import AMBER, GREEN, RED, Context, Result, state_root

AREA = "memory"
TIMEOUT_S = 15
DAY_S = 86_400
CAPTURE_DAYS = 2
MODEL_DAYS = 7


def _run(binary: Path, args: list, store: Path | None = None) -> str | None:
    env = {**os.environ, "ENGRAM_NO_UPDATE_CHECK": "1"}
    if store is not None:
        env["ENGRAM_DATA_DIR"] = str(store)
    try:
        done = subprocess.run(
            [str(binary), *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def check_stores(local_mcp: dict, state: Path, opt: Path) -> list:
    if "engram" not in local_mcp:
        return []
    found = sorted(Path(opt).glob("*/engram"))
    if not found or _run(found[-1], ["version"]) is None:
        return [
            Result(
                AREA,
                RED,
                f"engram binary missing or not answering under {opt}",
                fix="reinstall the pinned release (agent-memory design D1)",
            )
        ]
    binary = found[-1]
    root = Path(state) / "memory"
    orgs = sorted(p for p in root.glob("*") if p.is_dir()) if root.is_dir() else []
    if not orgs:
        return [Result(AREA, AMBER, f"no store folder under {root}: nothing saved yet")]
    results = []
    for store in orgs:
        if not os.access(store, os.W_OK):
            results.append(Result(AREA, RED, f"{store.name}: store not writable"))
            continue
        cloud = _run(binary, ["cloud", "status"], store) or ""
        if "not configured" not in cloud:
            results.append(
                Result(
                    AREA,
                    RED,
                    f"{store.name}: cloud sync is not off",
                    fix="remove the cloud setting",
                )
            )
    if not results:
        results.append(
            Result(
                AREA, GREEN, f"{binary.parent.name}: {len(orgs)} store(s), cloud off"
            )
        )
    return results


def _counts(store: Path) -> dict:
    """{agent: {status: notes}}.

    Raises:
        sqlite3.Error: the notes file cannot be read or written.
    """
    path = store / memory_notes.DB_NAME
    db = sqlite3.connect(f"{path.as_uri()}?mode=rw", uri=True, timeout=TIMEOUT_S)
    try:
        # Takes the write lock and gives it back: a read-only file raises here.
        db.execute("BEGIN IMMEDIATE")
        db.rollback()
        found: dict = {}
        for agent, status, count in db.execute(
            "SELECT agent, status, count(*) FROM notes GROUP BY agent, status"
        ):
            found.setdefault(agent, {})[status] = count
        return found
    finally:
        db.close()


def check_capture(loaded, home: Path, now: float) -> list:
    """Capture and its notes, when memory is on for some org."""
    orgs = loaded.memory_orgs()
    if not orgs:
        return []
    unit = f"{loaded.unit_prefix()}-memory.timer"
    status = memory_capture.read_status(loaded)
    results = []
    last = status.get("last_run")
    if not last or now - last > CAPTURE_DAYS * DAY_S:
        said = (
            f"last ran {int((now - last) / DAY_S)} days ago" if last else "has not run"
        )
        results.append(
            Result(
                AREA,
                AMBER,
                f"capture ({unit}) {said}",
                fix="python3 bin/memory_capture.py install",
            )
        )
    since = status.get("model_ok") or status.get("first_run")
    if since and now - since > MODEL_DAYS * DAY_S:
        results.append(
            Result(
                AREA,
                AMBER,
                f"the local model has not answered for {MODEL_DAYS} days: "
                "notes wait uncompared",
            )
        )
    for org in orgs:
        store = memory_notes.store_dir(loaded, org)
        if not (store / memory_notes.DB_NAME).exists():
            continue
        try:
            found = _counts(store)
        except sqlite3.Error as exc:
            results.append(Result(AREA, RED, f"{org}: notes not writable ({exc})"))
            continue
        for agent, counts in sorted(found.items()):
            shown = ", ".join(
                f"{counts.get(s, 0)} {s}"
                for s in ("candidate", "confirmed", "archived")
            )
            results.append(Result(AREA, GREEN, f"{agent}: {shown}", agent=agent))
    return results


def check_memory(ctx: Context) -> list:
    if ctx.loaded is None:
        return []
    return check_stores(
        ctx.loaded.local_mcp(), state_root(ctx), memory_save.DEFAULT_OPT
    ) + check_capture(ctx.loaded, ctx.home, time.time())
