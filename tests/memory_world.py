# Shared by the memory tests: a synthetic instance, engram and OpenCode store.

import json
import shutil
import sqlite3
import stat
import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "bin"))

import instance

ORDER = ["free", "deepseek", "codex", "copilot", "subscription"]


def build(tmp_path: Path, orgs=("acme",), memory=None):
    """An Instance with the agents planner@acme, docs@acme and a@globex."""
    home = tmp_path / "inst"
    shutil.copytree(ENGINE / "instance.example", home)
    data = json.loads((home / "instance.json").read_text())
    data["repo_root"] = str(tmp_path / "repos")
    data["orgs"] = {"acme": {}, "globex": {}, "personal": data["orgs"]["personal"]}
    data["memory"] = {"orgs": list(orgs)} if memory is None else memory
    (home / "instance.json").write_text(json.dumps(data))
    roster = json.loads((home / "roster.json").read_text())
    template = next(a for a in roster["agents"].values() if a["role"] == "analyst")
    for agent in ("planner@acme", "docs@acme", "a@globex"):
        name, _, org = agent.partition("@")
        folder = tmp_path / "repos" / org / name
        folder.mkdir(parents=True)
        roster["agents"][agent] = {**template, "home": str(folder), "org": org}
    roster["org_providers"] = {org: list(ORDER) for org in data["orgs"]}
    (home / "roster.json").write_text(json.dumps(roster))
    return instance.load(home)


# A stand-in for the engram CLI: the same output shapes, a JSON file as store.
FAKE = """#!/usr/bin/env python3
import json, os, re, sys
path = os.path.join(os.environ["ENGRAM_DATA_DIR"], "engram.json")
store = json.load(open(path)) if os.path.exists(path) else {}
args = sys.argv[1:]
def option(name):
    return args[args.index(name) + 1]
if args[0] == "save":
    number = str(max(map(int, store), default=0) + 1)
    store[number] = {"title": args[1], "content": args[2], "project": option("--project")}
    print('Memory saved: #%s "%s" (memory-note)' % (number, args[1]))
elif args[0] == "delete":
    store.pop(args[1], None)
elif args[0] == "search":
    words = set(args[1].lower().split())
    hits = [(n, e) for n, e in store.items() if e["project"] == option("--project")
            and words & set(re.findall(r"\\w+", e["content"].lower()))]
    hits.sort(key=lambda h: -len(words & set(re.findall(r"\\w+", h[1]["content"].lower()))))
    print("Found %d memories:\\n" % len(hits) if hits else "No memories found")
    for i, (n, e) in enumerate(hits[: int(option("--limit"))], 1):
        print("[%d] #%s (memory-note) \\u2014 %s\\n    %s\\n" % (i, n, e["title"], e["content"]))
elif args[0] == "hook":
    cwd = json.load(sys.stdin)["cwd"]
    print(json.dumps({"project": os.path.basename(cwd)}))
json.dump(store, open(path, "w"))
"""


def fake_engram(tmp_path: Path) -> Path:
    binary = tmp_path / "opt/engram/3.7.2/engram"
    binary.parent.mkdir(parents=True, exist_ok=True)
    binary.write_text(FAKE)
    binary.chmod(binary.stat().st_mode | stat.S_IXUSR)
    return binary


# The two OpenCode tables capture reads, as the installed release makes them.
SCHEMA = """
CREATE TABLE IF NOT EXISTS session_v2 (id text PRIMARY KEY, parent_id text,
  fork_session_id text, directory text NOT NULL, time_created integer,
  time_updated integer);
CREATE TABLE IF NOT EXISTS session_message (id text PRIMARY KEY,
  session_id text NOT NULL, type text NOT NULL, seq integer NOT NULL,
  time_created integer NOT NULL, data text NOT NULL);
"""
DAY_MS = 86_400_000
FIRST_MS = 1_796_083_200_000  # 2026-12-01 UTC


def user(text: str) -> tuple:
    return "user", {"text": text}


def assistant(text: str, tool: str = "") -> tuple:
    content = [{"type": "text", "text": text}]
    if tool:
        content.append({"type": "tool", "state": {"output": tool}})
    return "assistant", {"content": content}


def summary(*decisions: str) -> tuple:
    body = "## Objective\n- ship it\n\n## Decisions\n"
    body += "".join(f"- {d}\n" for d in decisions)
    return "compaction", {"summary": body}


def session(
    database: Path, session_id: str, folder, *messages, day=0, parent=None, fork=None
) -> None:
    database.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(database)
    db.executescript(SCHEMA)
    when = FIRST_MS + day * DAY_MS
    db.execute(
        "INSERT OR REPLACE INTO session_v2 VALUES (?,?,?,?,?,?)",
        (session_id, parent, fork, str(folder), when, when + len(messages)),
    )
    for seq, (kind, data) in enumerate(messages):
        db.execute(
            "INSERT OR REPLACE INTO session_message VALUES (?,?,?,?,?,?)",
            (f"msg_{session_id}_{seq}", session_id, kind, seq, when + seq,
             json.dumps(data)),
        )  # fmt: skip
    db.commit()
    db.close()
