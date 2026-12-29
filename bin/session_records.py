# ----------------------------------------------------------------------------
#  FILE     session_records.py
#  PURPOSE  One record per interactive session, readable with OpenCode off.
#  PART OF  retinue
#  CREATED  2026-12-28
# ----------------------------------------------------------------------------
#  WHY      The front-end stops an idle OpenCode, so the engine cannot ask a
#           server which sessions exist (est-6 D2).
#  READ     The plugin writes one JSON object on stdin:
#             {"session", "folder", "title", "busy", "pid", "mark"?,
#              "parent"?, "tokens"?, "cost"?, "model"?, "created"?}
#  GOTCHA   "Busy" counts only while the process that said so is alive: a
#           stopped OpenCode's sessions are idle.
# ----------------------------------------------------------------------------
"""Write and read the session records."""

import json
import os
import re
import sys
import time
from pathlib import Path

import instance
import session_shell
import state_paths

RECORDS_DIR = "sessions"
# What a front-end's first message carries so its session can be found.
MARK_RE = re.compile(r"\[front-mark:([0-9a-f]{16})\]")


def records_dir(loaded) -> Path:
    return state_paths.state_root(loaded.home) / RECORDS_DIR


def mark_line(mark: str) -> str:
    return f"[front-mark:{mark}]"


def _read(path: Path) -> dict | None:
    try:
        record = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def write(loaded, data: dict, now: float | None = None) -> None:
    """Merge one report into the session's record; a mark is kept for good.

    Raises:
        ValueError: not a session id, or no folder.
    """
    session = str(data.get("session") or "")
    if not session_shell.SESSION_ID_RE.match(session) or not data.get("folder"):
        raise ValueError("a record needs a session id and a folder")
    path = records_dir(loaded) / f"{session}.json"
    record = _read(path) or {"session": session}
    # A new turn brings a closed session back; its last idle report does not.
    if data.get("busy"):
        record.pop("closed", None)
    record.update(
        folder=str(data["folder"]),
        title=str(data.get("title") or ""),
        busy=bool(data.get("busy")),
        pid=int(data.get("pid") or 0),
        updated=time.time() if now is None else now,
    )
    for key in ("parent", "tokens", "cost", "model", "created"):
        if data.get(key) is not None:
            record[key] = data[key]
    if data.get("mark") and "mark" not in record:
        record["mark"] = str(data["mark"])
    _save(path, record)


def _save(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    partial = path.with_suffix(f".{os.getpid()}")
    partial.write_text(json.dumps(record))
    partial.replace(path)


def close(loaded, session: str) -> None:
    """Leave a session out of the lists until it takes another turn."""
    if not session_shell.SESSION_ID_RE.match(session):
        raise ValueError("not a session id")
    path = records_dir(loaded) / f"{session}.json"
    record = _read(path)
    if record:
        _save(path, {**record, "closed": True})


def _alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def read_all(loaded) -> list:
    """Every record, newest first, with `busy` true only if still so."""
    found = [_read(p) for p in records_dir(loaded).glob("*.json")]
    records = [r for r in found if r and not r.get("closed")]
    for record in records:
        record["busy"] = bool(record.get("busy")) and _alive(record.get("pid", 0))
    return sorted(records, key=lambda r: r.get("updated", 0), reverse=True)


def session_of_mark(loaded, mark: str) -> str | None:
    return next((r["session"] for r in read_all(loaded) if r.get("mark") == mark), None)


def main() -> int:
    try:
        write(instance.current(), json.loads(sys.stdin.read()))
    except (ValueError, OSError, instance.InstanceError) as exc:
        print(f"session record: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
