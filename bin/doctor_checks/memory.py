"""Doctor area `memory`: the local memory stores (agent-memory 3.5).

Runs only when the instance's `local_mcp` names `engram`. Checks the pinned
binary answers, every org store under `<state>/memory/` is writable, and
cloud sync is off for each. GOTCHA: items past their review date are not
checked yet; Engram's review queue is read with `mem_review`.
"""

import os
import subprocess
from pathlib import Path

import memory_save

from .core import AMBER, GREEN, RED, Context, Result, state_root

AREA = "memory"
TIMEOUT_S = 15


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


def check_memory(ctx: Context) -> list:
    if ctx.loaded is None:
        return []
    return check_stores(
        ctx.loaded.local_mcp(), state_root(ctx), memory_save.DEFAULT_OPT
    )
