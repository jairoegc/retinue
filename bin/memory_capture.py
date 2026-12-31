#!/usr/bin/env python3
# ----------------------------------------------------------------------------
#  FILE     memory_capture.py
#  PURPOSE  Take notes from past sessions and review them, from a user timer.
#  PART OF  retinue
#  CREATED  2026-12-31
# ----------------------------------------------------------------------------
#  WHY      Every memory waited for an agent to remember to save (est-33).
#           Code takes the notes; the only model is the local one, and all it
#           may do is join two notes that say the same (D4).
#  READ     OpenCode's session stores, read-only, on the host and outside
#           every box. Only sessions of roster agents in the orgs of
#           `memory.orgs`; each org's notes go to its own store.
#  GOTCHA   The stores are OpenCode's own schema and move between releases:
#           columns are looked up, and an unknown shape gives no notes.
# ----------------------------------------------------------------------------
"""Capture and review memory notes.

Usage:
    python3 bin/memory_capture.py run     # one pass; --again re-reads all
    python3 bin/memory_capture.py install # write and enable the user units
    python3 bin/memory_capture.py units   # print the user units, install nothing
"""

import argparse
import json
import logging
import re
import sqlite3
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

import instance
import ledger
import memory_notes
import memory_save
import provider_health
import state_paths
import user_units
from headless_opencode import DEFAULT_ACCOUNTS_ROOT

logger = logging.getLogger("memory_capture")

STATUS_FILE = "memory/capture.json"
# A session still being written is left for the next pass.
REST_S = 600
MODEL_TIMEOUT_S = 120
NOTE_CHARS = 400
CONTEXT_CHARS = 200
# The spike's prompt and the strict one; a pair is joined only when both say
# `same` (design D4 and the task 1 results).
_PAIR = "Two notes from a project's memory; B is newer than A.\nA: {a}\nB: {b}\n"
SPIKE_PROMPT = _PAIR + (
    "Answer with one word: same (B says what A says), contradicts (B changes or "
    "denies A), or different (they are about other things)."
)
STRICT_PROMPT = _PAIR + (
    "Most pairs are about different things, even when they share words or a "
    "topic.\n"
    "same: both state one single fact or rule; dropping either loses nothing.\n"
    "contradicts: both cannot be true at once; following B means breaking A.\n"
    "different: anything else, including one adding detail or a related rule.\n"
    "If unsure, answer different. Answer with one word: same, contradicts or "
    "different."
)
PROMPTS = (SPIKE_PROMPT, STRICT_PROMPT)
ROLES = ("user", "assistant", "compaction")
CURRENT_TABLE = "session_message"


# --[ 1. reading sessions ]----------------------------------------------------


def databases(root: Path = DEFAULT_ACCOUNTS_ROOT) -> list:
    return sorted(Path(root).glob("*/data/opencode/*.db"))


def _connect(database: Path) -> sqlite3.Connection:
    db = sqlite3.connect(f"{Path(database).as_uri()}?mode=ro", uri=True, timeout=30)
    db.row_factory = sqlite3.Row
    return db


def _tables(db) -> dict:
    """{table: its column names}."""
    names = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    return {
        name: {c[1] for c in db.execute(f'PRAGMA table_info("{name}")')}
        for (name,) in names
    }


def sessions(database: Path) -> dict:
    """{session id: {database, folder, parent, created, updated}}."""
    found: dict = {}
    db = _connect(database)
    try:
        for table, columns in _tables(db).items():
            if not {"id", "directory"} <= columns:
                continue
            for row in db.execute(f'SELECT * FROM "{table}"'):
                row = dict(row)
                sid = str(row["id"])
                if not sid.startswith("ses_") or not row["directory"]:
                    continue
                created = (row.get("time_created") or 0) / 1000
                found[sid] = {
                    "database": database,
                    "folder": row["directory"],
                    # A subagent or a fork carries its source's text.
                    "parent": row.get("parent_id") or row.get("fork_session_id"),
                    "subagent": bool(row.get("parent_id")),
                    "created": created,
                    "updated": (row.get("time_updated") or 0) / 1000 or created,
                }
    finally:
        db.close()
    return found


def _data(raw) -> dict:
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _text_of(role: str, data: dict) -> str:
    """What was said: never a tool's input or output."""
    if role == "compaction":
        return str(data.get("summary") or data.get("text") or "")
    if isinstance(data.get("content"), list):
        parts = [p for p in data["content"] if isinstance(p, dict)]
    else:
        parts = [{"type": data.get("type", "text"), "text": data.get("text")}]
    return "\n".join(
        str(p["text"])
        for p in parts
        if p.get("type") in (None, "text") and p.get("text")
    )


def messages(database: Path, session: str) -> list:
    """[(role, text, seconds)] of one session, in order."""
    found, roles = [], {}
    db = _connect(database)
    try:
        tables = [
            (name, columns)
            for name, columns in _tables(db).items()
            if {"session_id", "data"} <= columns
        ]
        # The current table first, then messages before their parts, which take
        # the message's role.
        for name, columns in sorted(
            tables, key=lambda t: (t[0] != CURRENT_TABLE, "message_id" in t[1])
        ):
            # A migrated store may keep the old copy of the same messages.
            if found and name != CURRENT_TABLE and CURRENT_TABLE in dict(tables):
                break
            order = "seq" if "seq" in columns else "rowid"
            query = f'SELECT * FROM "{name}" WHERE session_id=? ORDER BY {order}'
            for row in db.execute(query, (session,)):
                row = dict(row)
                data = _data(row["data"])
                if "message_id" in columns:
                    role = roles.get(row["message_id"])
                else:
                    role = row.get("type") or data.get("role") or data.get("type")
                    roles[row.get("id")] = role
                if role not in ROLES:
                    continue
                text = _text_of(role, data)
                if text:
                    found.append((role, text, (row.get("time_created") or 0) / 1000))
    finally:
        db.close()
    return found


# --[ 2. extraction ]----------------------------------------------------------

HEADING = re.compile(r"^#+\s*(.*?)\s*:?\s*$")
BULLET = re.compile(r"^(?:[-*]|\d+[.)])\s+(.*)")
OBJECTIVE = re.compile(r"^## Objective\s*$", re.MULTILINE)
SUMMARY_KINDS = {"requirements": "requirement", "decisions": "decision"}
# A line that opens by correcting. Matched at its start, so a question or a
# passing "never" is not one.
CORRECTION = re.compile(
    r"^(?:no[,.:]\s|nope\b|don'?t\b|do not\b|stop \w+ing\b|never\b|always\b|"
    r"instead\b|not like that\b|that(?:'s| is) (?:wrong|not)\b|wrong\b|"
    r"actually[,:]|i (?:said|told you)\b|"
    r"nunca\b|siempre\b|deja de\b|en (?:vez|lugar) de\b|as[ií] no\b|"
    r"est[aá] mal\b|te (?:dije|ped[ií])\b|no (?:uses|hagas|pongas|agregues|"
    r"quiero|debes|es as[ií])\b)",
    re.IGNORECASE,
)
# Said anywhere in a line. Wide on purpose: only the operator confirms a note,
# so a wrong match costs one line in their list.
CHANGED = re.compile(
    r"\b(?:ya no|no longer|not anymore|mejor no|no quiero|no queremos|prefiero|"
    r"preferimos|recuerda que|acu[eé]rdate|a partir de ahora|de ahora en adelante|"
    r"en vez de|en lugar de|siempre|nunca|we (?:don't|do not|no longer)|"
    r"i (?:don't want|prefer)|remember that|from now on|instead of|always|never)\b"
    r"|^vamos,? no\b",
    re.IGNORECASE,
)
QUOTED = re.compile(
    r"```.*?(?:```|\Z)|<pasted_content.*?</pasted_content[^>]*>", re.DOTALL
)


def section_bullets(text: str, wanted: dict):
    """(kind, bullet) under the headings named in `wanted`."""
    kind = None
    for line in text.splitlines():
        if line.startswith("#"):
            found = HEADING.match(line)
            kind = wanted.get(found.group(1).lower()) if found else None
            continue
        item = BULLET.match(line) if kind else None
        # Short items are headings in disguise or "(none)".
        if item and len(item.group(1).strip()) > 28:
            yield kind, item.group(1).strip()[:NOTE_CHARS]


def corrections(text: str):
    """The operator's correcting lines, as written."""
    # A message opening with a tag or a bracket is the engine's or an agent's.
    if text.lstrip().startswith(("[", "<background", "<system")):
        return
    for line in QUOTED.sub("", text).splitlines():
        line = line.strip()
        if not 12 < len(line) <= NOTE_CHARS or line.endswith("?"):
            continue
        if CORRECTION.match(line) or CHANGED.search(line):
            yield line


def last_sentence(text: str) -> str:
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n+", text) if p.strip()]
    return parts[-1][-CONTEXT_CHARS:] if parts else ""


def extract(said: list, operator: bool) -> list:
    """[(kind, text, context, seconds)] from one session's messages."""
    notes, answered = [], ""
    for role, text, when in said:
        if role == "user":
            # Nothing to correct before an agent spoke.
            if operator and answered:
                notes += [
                    ("correction", line, answered, when) for line in corrections(text)
                ]
            continue
        wanted = {"key learnings": "learning"}
        # Without an operator the summary's bullets are the task's own
        # instructions, not anything to remember.
        if operator and OBJECTIVE.search(text):
            wanted.update(SUMMARY_KINDS)
        notes += [(k, b, "", when) for k, b in section_bullets(text, wanted)]
        if role == "assistant":
            answered = last_sentence(text)
    return notes


# --[ 3. the local model ]-----------------------------------------------------


def verdict(reply: str) -> str:
    said = re.findall(r"same|contradicts|different", reply.lower())
    return said[-1] if said else ""


def local_model(roster: dict):
    """`ask(prompt) -> word` on the roster's local provider; None when down."""
    record = (roster.get("providers") or {}).get("local") or {}
    base = ((record.get("opencode") or {}).get("options") or {}).get("baseURL")
    models = (record.get("models") or {}).get("fast") or []
    health = provider_health.health_record(roster, "local")
    if not base or not models or (health and provider_health.probe(health)):
        return None

    def ask(prompt: str) -> str:
        body = {
            "model": models[0],
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 1024,
            "temperature": 0,
        }
        request = urllib.request.Request(
            f"{base.rstrip('/')}/chat/completions",
            json.dumps(body).encode(),
            {"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=MODEL_TIMEOUT_S) as reply:
            answer = json.load(reply)["choices"][0]["message"]["content"]
        return verdict(answer or "")

    return ask


# --[ 4. one pass ]------------------------------------------------------------


def read_status(loaded) -> dict:
    try:
        path = state_paths.state_root(loaded.home) / STATUS_FILE
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def _write_status(loaded, status: dict) -> None:
    path = state_paths.state_root(loaded.home) / STATUS_FILE
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_text(json.dumps(status))


def delegated_sessions(loaded) -> set:
    """Sessions whose prompts an agent wrote."""
    base = state_paths.state_root(loaded.home) / "delegations"
    files = [*base.glob("*.jsonl"), ledger.legacy_path(base)]
    return {row.get("session_id") for f in files for row in ledger.read(f)}


def _root(found: dict, sid: str) -> str:
    """The session whose text this one carries, for counting support."""
    seen = {sid}
    while (parent := found.get(sid, {}).get("parent")) and parent not in seen:
        sid = parent
        seen.add(sid)
    return sid


def capture(loaded, stores: dict, found: dict, now: float) -> dict:
    """Read every rested, grown session of a turned-on agent, oldest first.

    Args:
        stores: {org: (db, store folder)}.
    """
    done = {"sessions": 0, "notes": 0}
    delegated = delegated_sessions(loaded)
    projects: dict = {}
    for sid, info in sorted(found.items(), key=lambda i: (i[1]["created"], i[0])):
        if now - info["updated"] < REST_S:
            continue
        agent = memory_notes.agent_for(loaded, info["folder"])
        if agent is None:
            continue
        db, store = stores[agent.org]
        old = db.execute("SELECT updated FROM seen WHERE session=?", (sid,)).fetchone()
        if old and old["updated"] >= info["updated"]:
            continue
        try:
            said = messages(info["database"], sid)
        except sqlite3.Error as exc:
            logger.warning("%s not read: %s", sid, exc)
            continue
        operator = not info["subagent"] and sid not in delegated
        for kind, text, context, when in extract(said, operator):
            # Fails closed: without the guard this raises and nothing is kept.
            if memory_save._secret_in(f"{text}\n{context}"):
                logger.warning("a note of %s holds a secret; not stored", agent.id)
                continue
            if agent.id not in projects:
                projects[agent.id] = memory_notes.project_of(
                    stores["binary"], store, agent.home
                )
            date = datetime.fromtimestamp(
                when or info["created"], loaded.timezone()
            ).date()
            memory_notes.add(
                db,
                agent.id,
                projects[agent.id],
                kind,
                text,
                context,
                date.isoformat(),
                _root(found, sid),
            )
            done["notes"] += 1
        db.execute("INSERT OR REPLACE INTO seen VALUES (?,?)", (sid, info["updated"]))
        db.commit()
        done["sessions"] += 1
    return done


def review(db, binary: Path, store: Path, ask) -> bool:
    """Join each waiting note to a close one that says the same.

    Stops at the first failure of the model or the search: what is left waits.

    Returns:
        False when the model failed.
    """
    waiting = db.execute(
        "SELECT id FROM notes WHERE reviewed=0"
        " AND status IN ('candidate','confirmed') ORDER BY date, id"
    ).fetchall()
    for (note_id,) in waiting:
        row = memory_notes.note(db, note_id)
        near = memory_notes.closest(db, binary, store, row)
        if near is None:
            return True
        for other in near:
            a, b = sorted((other, row), key=lambda r: (r["date"], r["id"]))
            pair = {"a": memory_notes.full_text(a), "b": memory_notes.full_text(b)}
            try:
                same = all(ask(p.format(**pair)) == "same" for p in PROMPTS)
            except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
                logger.warning("local model failed: %s", exc)
                return False
            if same:
                memory_notes.join(db, note_id, other["id"])
                break
        db.execute("UPDATE notes SET reviewed=1 WHERE id=?", (note_id,))
        db.commit()
    return True


def run(
    loaded,
    *,
    databases: list,
    binary: Path | None,
    ask,
    now: float | None = None,
    again: bool = False,
) -> dict:
    """One pass: capture, mirror into Engram, review, mirror again.

    Args:
        ask: the local model, or None when it does not answer.
        again: read every session anew; notes already kept are not repeated.
    """
    now = time.time() if now is None else now
    orgs = loaded.memory_orgs()
    if not orgs:
        return {"sessions": 0, "notes": 0}
    found: dict = {}
    for database in databases:
        try:
            for sid, info in sessions(database).items():
                if sid not in found or info["updated"] > found[sid]["updated"]:
                    found[sid] = info
        except sqlite3.Error as exc:
            logger.warning("%s not read: %s", database.name, exc)
    stores: dict = {}
    for org in orgs:
        store = memory_notes.store_dir(loaded, org)
        stores[org] = (memory_notes.open_db(store), store)
        if again:
            stores[org][0].execute("DELETE FROM seen")
    try:
        done = capture(loaded, {**stores, "binary": binary}, found, now)
        logger.info("captured %s; reviewing", done)
        answered = ask is not None
        for db, store in stores.values():
            if binary is None:
                continue
            memory_notes.sync(db, binary, store)
            if ask is not None:
                answered = review(db, binary, store, ask) and answered
                memory_notes.sync(db, binary, store)
            db.commit()
    finally:
        for db, _ in stores.values():
            db.close()
    status = read_status(loaded)
    status.setdefault("first_run", now)
    status["last_run"] = now
    if answered:
        status["model_ok"] = now
    _write_status(loaded, status)
    return done


# --[ 5. the unit ]------------------------------------------------------------


def units(script: Path, prefix: str) -> dict:
    name = f"{prefix}-memory"
    return {
        f"{name}.service": (
            "[Unit]\nDescription=Capture and review agent memory\n\n"
            "[Service]\nType=oneshot\nNice=19\nCPUSchedulingPolicy=idle\n"
            "IOSchedulingClass=idle\n"
            "Environment=PATH=%h/.local/bin:/usr/bin:/bin\n"
            f"ExecStart=/usr/bin/python3 {script} run\n"
        ),
        f"{name}.timer": (
            "[Unit]\nDescription=Capture and review agent memory\n\n[Timer]\n"
            f"OnBootSec=10min\nOnUnitInactiveSec=1h\nUnit={name}.service\n\n"
            "[Install]\nWantedBy=timers.target\n"
        ),
    }


def install(loaded, unit_dir: Path = user_units.UNIT_DIR, run=None) -> dict:
    """Write and enable the capture units, naming the installed engine."""
    script = instance.engine_dir(loaded.home) / "bin" / "memory_capture.py"
    prefix = loaded.unit_prefix()
    found = units(script, prefix)
    return user_units.install(found, [f"{prefix}-memory.timer"], unit_dir, run)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="memory_capture.py")
    parser.add_argument("action", choices=("run", "units", "install"))
    parser.add_argument("--again", action="store_true", help="re-read all sessions")
    args = parser.parse_args(argv)
    loaded = instance.current_or_exit()
    if args.action == "units":
        for name, text in units(Path(__file__), loaded.unit_prefix()).items():
            print(f"# {name}\n{text}")
        return 0
    if args.action == "install":
        print(json.dumps(install(loaded), indent=2))
        return 0
    if not loaded.memory_orgs():
        logger.info("memory is on for no org")
        return 0
    binary = memory_notes.engram_binary()
    if binary is None:
        logger.warning("no engram binary: notes are captured but not reviewed")
    done = run(
        loaded,
        databases=databases(),
        binary=binary,
        ask=local_model(loaded.roster),
        again=args.again,
    )
    logger.info("%s", done)
    return 0


if __name__ == "__main__":
    sys.exit(main())
