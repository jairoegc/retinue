#!/usr/bin/env python3
"""Why capture finds no corrections. Prints counts and field names, no text.

Run on the host, outside any session: python3 <this file>
"""

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "bin"))

import instance  # noqa: E402
import memory_capture as mc  # noqa: E402
import memory_notes  # noqa: E402

loaded = instance.current_or_exit()
delegated = mc.delegated_sessions(loaded)
count: Counter = Counter()
shapes: Counter = Counter()

for database in mc.databases():
    found = mc.sessions(database)
    mine = [
        sid
        for sid, info in found.items()
        if memory_notes.agent_for(loaded, info["folder"])
    ]
    count["sessions of roster agents"] += len(mine)
    operator = [s for s in mine if not found[s]["subagent"] and s not in delegated]
    count["of those, with an operator"] += len(operator)
    db = mc._connect(database)
    for sid in operator:
        said = mc.messages(database, sid)
        answered = False
        for role, text, _ in said:
            count[f"messages read: {role}"] += 1
            if role == "assistant":
                answered = True
            elif role == "user" and answered:
                count["user messages after a reply"] += 1
                if text.lstrip().startswith(("[", "<background", "<system")):
                    count["  skipped: opens with a tag or bracket"] += 1
                count["  correcting lines"] += len(list(mc.corrections(text)))
        for table, columns in mc._tables(db).items():
            if not {"session_id", "data"} <= columns:
                continue
            query = f'SELECT * FROM "{table}" WHERE session_id=?'
            for row in db.execute(query, (sid,)):
                row = dict(row)
                data = mc._data(row["data"])
                kind = row.get("type") or data.get("role") or data.get("type")
                shapes[f"{table} {kind}: {sorted(data)}"] += 1
    db.close()

print(json.dumps(count, indent=2))
for shape, times in shapes.most_common(20):
    print(times, shape)
