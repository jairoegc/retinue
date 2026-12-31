#!/usr/bin/env python3
"""EST-33 task 1: can the local model compare real notes? The operator runs it.

Takes the Requirements and Decisions bullets of compaction summaries from the
operator's own sessions, shows 50 close pairs to label, then asks the local
model the same and counts. Nothing leaves the machine; labels are kept in
~/memory-pairs.json so it can be stopped and resumed.
"""

import difflib
import json
import random
import re
import sqlite3
import sys
import urllib.request
from pathlib import Path

ACCOUNT = Path.home() / ".local/share/retinue/opencode/front-retinue/data/opencode"
FOLDERS = (str(Path.home() / "repo/jairoegc"), str(Path.home() / "repo/agents"))
MODEL_URL = "http://127.0.0.1:1919/v1/chat/completions"
MODEL = "gpt-oss-20b"
LABELS = Path.home() / "memory-pairs.json"
PAIRS = 50
ANSWERS = {"s": "same", "c": "contradicts", "d": "different"}
HEADING = re.compile(r"^#+\s*(Requirements|Decisions)\s*$", re.IGNORECASE)
PROMPT = (
    "Two notes from a project's memory; B is newer than A.\n"
    "A: {a}\nB: {b}\n"
    "Answer with one word: same (B says what A says), contradicts (B changes or "
    "denies A), or different (they are about other things)."
)


def strings(value):
    """Every string inside a value, reading JSON text as JSON."""
    if isinstance(value, str):
        if value[:1] in "{[":
            try:
                yield from strings(json.loads(value))
                return
            except ValueError:
                pass
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def bullets(text: str):
    # Only a compaction summary; a document the agent read has no Objective.
    if not re.search(r"^## Objective\s*$", text, re.MULTILINE):
        return
    wanted = False
    for line in text.splitlines():
        if line.startswith("#"):
            wanted = bool(HEADING.match(line.strip()))
        elif wanted and line.startswith(("- ", "* ")) and len(line) > 30:
            yield line[2:].strip()[:400]


def rows(database: Path):
    db = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        for row in db.execute(f'SELECT * FROM "{table}"'):
            yield dict(row)
    db.close()


def session_of(row: dict) -> str | None:
    named = [v for k, v in row.items() if "session" in k.lower() or k == "id"]
    named += list(row.values())
    return next((v for v in named if isinstance(v, str) and v.startswith("ses_")), None)


def notes(account: Path = ACCOUNT, folders: tuple = FOLDERS) -> dict:
    """{note: session} from the sessions whose folder is one of the operator's."""
    ours, found = set(), []
    for database in sorted(account.glob("*.db")):
        for row in rows(database):
            session = session_of(row)
            if not session:
                continue
            for value in row.values():
                for text in strings(value):
                    if text.startswith(folders):
                        ours.add(session)
                    found += [(note, session) for note in bullets(text)]
    return {note: session for note, session in found if session in ours}


def close_pairs(found: dict, count: int = PAIRS) -> list:
    """Pairs that look alike, from all levels of likeness, not identical."""
    listed = sorted(found)
    words = {n: set(re.findall(r"\w{4,}", n.lower())) for n in listed}
    scored = []
    for i, a in enumerate(listed):
        for b in listed[i + 1 :]:
            shared = words[a] & words[b]
            if len(shared) < 3:
                continue
            # Near-identical stays in: one changed number is a contradiction.
            scored.append((difflib.SequenceMatcher(None, a, b).ratio(), a, b))
    scored.sort()
    step = max(1, len(scored) // count)
    picked = [(a, b) for _, a, b in scored[::-1][::step]][:count]
    random.Random(33).shuffle(picked)
    return picked


def ask(a: str, b: str) -> str:
    body = {
        "model": MODEL,
        "messages": [{"role": "user", "content": PROMPT.format(a=a, b=b)}],
        "max_tokens": 1024,
        "temperature": 0,
    }
    request = urllib.request.Request(
        MODEL_URL, json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=120) as reply:
        text = json.load(reply)["choices"][0]["message"]["content"] or ""
    said = re.findall(r"same|contradicts|different", text.lower())
    return said[-1] if said else "no answer"


def label(pairs: list) -> list:
    done = json.loads(LABELS.read_text()) if LABELS.exists() else []
    seen = {(d["a"], d["b"]) for d in done}
    for a, b in pairs:
        if len(done) >= PAIRS or (a, b) in seen:
            continue
        print(f"\n[{len(done) + 1}/{len(pairs)}]\n A: {a}\n B: {b}")
        answer = ""
        while answer not in (*ANSWERS, "q"):
            answer = input("s = same, c = B contradicts A, d = different, q: ")
        if answer == "q":
            sys.exit("saved; run it again to go on")
        done.append({"a": a, "b": b, "you": ANSWERS[answer]})
        LABELS.write_text(json.dumps(done, indent=1))
    return done


def main() -> None:
    try:
        ask("The service listens on port 80.", "The service listens on port 81.")
    except OSError as exc:
        sys.exit(f"the local model does not answer ({exc}); start it first")
    found = notes()
    print(f"{len(found)} notes from {len(set(found.values()))} sessions")
    pairs = close_pairs(found)
    if len(pairs) < PAIRS:
        print(f"only {len(pairs)} close pairs")
    done = label(pairs)
    wrong: dict = {}
    for item in done:
        item["model"] = ask(item["a"], item["b"])
        if item["model"] != item["you"]:
            key = f"you {item['you']}, model {item['model']}"
            wrong[key] = wrong.get(key, 0) + 1
    LABELS.write_text(json.dumps(done, indent=1))
    right = len(done) - sum(wrong.values())
    print(f"\nagreement: {right}/{len(done)}")
    for key, count in sorted(wrong.items()):
        print(f"  {count} x {key}")


if __name__ == "__main__":
    main()
