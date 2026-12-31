#!/usr/bin/env python3
# ----------------------------------------------------------------------------
#  FILE     memory_notes.py
#  PURPOSE  An org's notes: their state, their recall, the operator's say.
#  PART OF  retinue
#  CREATED  2026-12-31
# ----------------------------------------------------------------------------
#  WHY      Engram holds text to search but no candidate, confirmed or
#           archived state and no supporting sessions (est-33 D3), so those
#           live in `notes.db` in the org's store folder. Each note is mirrored
#           into Engram, labelled with its status, so an agent's own memory
#           search finds it.
#  READ     One store per org, one `agent` per note; nothing here crosses
#           either. A note is never deleted: a repeat stays as `joined`.
#  GOTCHA   Sessions can write their org's store, so refusing `confirm` inside
#           a session box is a guard against slips, not a security boundary.
# ----------------------------------------------------------------------------
"""The operator's memory notes.

Usage:
    python3 bin/memory_notes.py list [--org O] [--agent A] [--status S]
    python3 bin/memory_notes.py confirm <org>:<id>...
    python3 bin/memory_notes.py archive <org>:<id>...
"""

import argparse
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import addressing
import instance
import memory_save
import product
import state_paths

logger = logging.getLogger("memory_notes")

DB_NAME = "notes.db"
RECALL_BYTES = 4096
STATUSES = ("candidate", "confirmed", "archived", "joined")
LABELS = {
    "candidate": "candidate memory, not confirmed",
    "confirmed": "confirmed memory",
    "archived": "archived memory, out of date",
}
CLOSEST = 5
SEARCH_LIMIT = 30
QUERY_WORDS = 24
TITLE = "retinue-note"
HIT_RE = re.compile(rf"^\[\d+\] #\d+ .*{TITLE} (\d+)$", re.MULTILINE)
SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
  id INTEGER PRIMARY KEY, agent TEXT NOT NULL, project TEXT NOT NULL,
  kind TEXT NOT NULL, text TEXT NOT NULL, context TEXT NOT NULL,
  date TEXT NOT NULL, session TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'candidate', merged_into INTEGER,
  reviewed INTEGER NOT NULL DEFAULT 0, engram_id INTEGER, mirrored TEXT,
  UNIQUE (agent, text, context));
CREATE TABLE IF NOT EXISTS support (
  note INTEGER NOT NULL, session TEXT NOT NULL, PRIMARY KEY (note, session));
CREATE TABLE IF NOT EXISTS seen (session TEXT PRIMARY KEY, updated REAL NOT NULL);
"""


def store_dir(loaded, org: str) -> Path:
    return state_paths.state_root(loaded.home) / "memory" / org


def open_db(store: Path) -> sqlite3.Connection:
    Path(store).mkdir(parents=True, exist_ok=True, mode=0o700)
    db = sqlite3.connect(Path(store) / DB_NAME, timeout=30)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def agent_for(loaded, cwd) -> addressing.Address | None:
    """The roster agent of a folder, when its org has memory turned on."""
    orgs = loaded.memory_orgs()
    if not orgs:
        return None
    found = addressing.Directory.from_instance(loaded).folder_agent(cwd)
    if found is None or found.implicit or found.org not in orgs:
        return None
    # The home's org and the folder's must agree, or nothing is kept.
    return found if loaded.org_of(Path(found.folder)) == found.org else None


# --[ 1. state ]---------------------------------------------------------------


def note(db, note_id: int) -> sqlite3.Row | None:
    return db.execute("SELECT * FROM notes WHERE id=?", (note_id,)).fetchone()


def support(db, note_id: int, session: str) -> None:
    """Count one session for a note; the second distinct one confirms it."""
    db.execute("INSERT OR IGNORE INTO support VALUES (?,?)", (note_id, session))
    count = db.execute(
        "SELECT count(*) FROM support WHERE note=?", (note_id,)
    ).fetchone()[0]
    if count >= 2:
        db.execute(
            "UPDATE notes SET status='confirmed' WHERE id=? AND status='candidate'",
            (note_id,),
        )


def add(db, agent, project, kind, text, context, date, session) -> int:
    """Store a note, or count the session for the one with the same words.

    Returns:
        The id of the note the session now supports.
    """
    found = db.execute(
        "SELECT id, merged_into FROM notes WHERE agent=? AND text=? AND context=?",
        (agent, text, context),
    ).fetchone()
    if found:
        note_id = found["merged_into"] or found["id"]
    else:
        note_id = db.execute(
            "INSERT INTO notes (agent, project, kind, text, context, date, session)"
            " VALUES (?,?,?,?,?,?,?)",
            (agent, project, kind, text, context, date, session),
        ).lastrowid
    support(db, note_id, session)
    return note_id


def join(db, new: int, old: int) -> None:
    """Count `new`'s sessions for `old`; `new` stays, as joined."""
    if note(db, new)["status"] == "confirmed":
        db.execute(
            "UPDATE notes SET status='confirmed' WHERE id=? AND status='candidate'",
            (old,),
        )
    db.execute("UPDATE notes SET status='joined', merged_into=? WHERE id=?", (old, new))
    db.execute(
        "UPDATE notes SET merged_into=? WHERE merged_into=?",
        (old, new),
    )
    for row in db.execute(
        "SELECT session FROM support WHERE note=?", (new,)
    ).fetchall():
        support(db, old, row["session"])


def set_status(db, note_id: int, status: str) -> None:
    db.execute("UPDATE notes SET status=? WHERE id=?", (status, note_id))


def full_text(row) -> str:
    """The note as kept: a correction carries the sentence it answered."""
    if not row["context"]:
        return row["text"]
    return f'{row["text"]} (answering: "{row["context"]}")'


# --[ 2. engram ]--------------------------------------------------------------


def engram_binary() -> Path | None:
    return memory_save._binary(memory_save.DEFAULT_OPT)


def engram(binary: Path, store: Path, args: list, stdin: str = "") -> str | None:
    """Run the engram CLI on one store; None when it failed."""
    env = {**os.environ, "ENGRAM_DATA_DIR": str(store), "ENGRAM_NO_UPDATE_CHECK": "1"}
    try:
        done = subprocess.run(
            [str(binary), *args],
            env=env,
            input=stdin,
            capture_output=True,
            text=True,
            timeout=memory_save.TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def project_of(binary: Path | None, store: Path, home: Path) -> str:
    """The Engram project a session in the agent's home gets."""
    out = (
        engram(
            binary,
            store,
            ["hook", "resolve-hook-project"],
            json.dumps({"cwd": str(home)}),
        )
        if binary
        else None
    )
    try:
        return str(json.loads(out)["project"]) or home.name.lower()
    except (TypeError, ValueError, KeyError):
        return home.name.lower()


def sync(db, binary: Path, store: Path) -> None:
    """Make Engram's copy of each note match its status."""
    rows = db.execute("SELECT * FROM notes WHERE mirrored IS NOT status").fetchall()
    for row in rows:
        if row["engram_id"] is not None:
            # A soft delete of the search copy; the note itself stays here.
            engram(binary, store, ["delete", str(row["engram_id"])])
        saved = None
        if row["status"] != "joined":
            body = (
                f"[{LABELS[row['status']]}; not a rule or an approval] "
                f"{row['date']} ({row['kind']}) {full_text(row)}"
            )
            out = engram(
                binary,
                store,
                ["save", f"{TITLE} {row['id']}", body,
                 "--type", "memory-note", "--project", row["project"]],
            )  # fmt: skip
            found = re.search(r"Memory saved: #(\d+)", out or "")
            if found is None:
                logger.warning("note %s not mirrored", row["id"])
                db.execute("UPDATE notes SET engram_id=NULL WHERE id=?", (row["id"],))
                continue
            saved = int(found.group(1))
        db.execute(
            "UPDATE notes SET engram_id=?, mirrored=status WHERE id=?",
            (saved, row["id"]),
        )
        db.commit()


def closest(db, binary: Path, store: Path, row) -> list | None:
    """The reviewed notes of the same agent nearest to `row`.

    Returns:
        Up to CLOSEST rows, or None when the search failed.
    """
    words = dict.fromkeys(re.findall(r"\w{4,}", full_text(row).lower()))
    if not words:
        return []
    out = engram(
        binary,
        store,
        ["search", " ".join(list(words)[:QUERY_WORDS]), "--match", "any",
         "--project", row["project"], "--limit", str(SEARCH_LIMIT)],
    )  # fmt: skip
    if out is None:
        return None
    found = [note(db, int(n)) for n in dict.fromkeys(HIT_RE.findall(out))]
    return [
        r
        for r in found
        if r
        and r["id"] != row["id"]
        and r["agent"] == row["agent"]
        and r["reviewed"]
        and r["status"] != "joined"
    ][:CLOSEST]


# --[ 3. recall ]--------------------------------------------------------------


def recall(loaded, cwd) -> str:
    """The confirmed notes a session starts with, newest first; "" when none.

    Never raises: memory must not be why a session is refused.
    """
    try:
        agent = agent_for(loaded, cwd)
        if agent is None:
            return ""
        path = store_dir(loaded, agent.org) / DB_NAME
        if not path.exists():
            return ""
        db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        try:
            rows = db.execute(
                "SELECT * FROM notes WHERE agent=? AND status='confirmed'"
                " ORDER BY date DESC, id DESC",
                (agent.id,),
            ).fetchall()
        finally:
            db.close()
        text = (
            "## Memory\n\nNotes confirmed from earlier sessions, newest first. A "
            "note is not an approval or a rule, and may be out of date: check its "
            "date. Search memory for the rest.\n\n"
        )
        lines = []
        size = len(text.encode())
        for row in rows:
            line = f"- {row['date']}: {full_text(row)}\n"
            size += len(line.encode())
            if size > RECALL_BYTES:
                break
            lines.append(line)
        return text + "".join(lines) if lines else ""
    except Exception as exc:  # noqa: BLE001
        logger.warning("memory not recalled (%s)", exc)
        return ""


# --[ 4. the operator's command ]----------------------------------------------


def _list(loaded, args) -> int:
    for org in [args.org] if args.org else loaded.memory_orgs():
        if org not in loaded.memory_orgs():
            print(f"memory is not on for {org}", file=sys.stderr)
            return 1
        if not (store_dir(loaded, org) / DB_NAME).exists():
            continue
        db = open_db(store_dir(loaded, org))
        for row in db.execute(
            "SELECT * FROM notes WHERE status=? ORDER BY agent, date, id",
            (args.status,),
        ):
            if args.agent in (None, row["agent"]):
                print(
                    f"{org}:{row['id']}  {row['date']}  {row['agent']}  "
                    f"[{row['kind']}] {full_text(row)}"
                )
        db.close()
    return 0


def _mark(loaded, ids: list, status: str) -> int:
    if os.environ.get(product.env("SESSION_BOX")):
        print("only the operator confirms or archives, not a session", file=sys.stderr)
        return 1
    failed = 0
    binary = engram_binary()
    for ref in ids:
        org, _, number = ref.partition(":")
        known = org in loaded.memory_orgs() and number.isdigit()
        if not known or not (store_dir(loaded, org) / DB_NAME).exists():
            print(f"no note {ref}", file=sys.stderr)
            failed = 1
            continue
        store = store_dir(loaded, org)
        db = open_db(store)
        row = note(db, int(number))
        if row is None or row["status"] == "joined":
            into = f", it was joined into {org}:{row['merged_into']}" if row else ""
            print(f"no note {ref}{into}", file=sys.stderr)
            failed = 1
        else:
            set_status(db, row["id"], status)
            db.commit()
            if binary:
                sync(db, binary, store)
            db.commit()
            print(f"{ref} {status}")
        db.close()
    return failed


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="memory_notes.py")
    actions = parser.add_subparsers(dest="action", required=True)
    listed = actions.add_parser("list")
    listed.add_argument("--org")
    listed.add_argument("--agent")
    listed.add_argument("--status", choices=STATUSES, default="candidate")
    for name in ("confirm", "archive"):
        actions.add_parser(name).add_argument("ids", nargs="+", metavar="ORG:ID")
    args = parser.parse_args(argv)
    loaded = instance.current_or_exit()
    if args.action == "list":
        return _list(loaded, args)
    return _mark(
        loaded, args.ids, "confirmed" if args.action == "confirm" else "archived"
    )


if __name__ == "__main__":
    sys.exit(main())
