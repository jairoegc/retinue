"""Probes 1.1 and 1.2 of front-end-delivery. The operator runs this; a session
cannot (the gate keeps sessions away from server passwords and the t3 CLI).

    python3 openspec/changes/front-end-delivery/probes/probe_1_1_1_2.py

1.1  Starts a throwaway OpenCode server (temporary HOME, 127.0.0.1:4196, a
     random password made here and never printed, only retinue's plugin) and
     asks when the mail delivery tick first runs: with no request, after a
     session list, after a session is created. The tick's first run creates
     the throwaway mailbox store. The real server is never touched.
1.2  Lists the real front-end's threads and the real server's sessions (read
     only) and counts how many threads match exactly one session, by title or
     by model, within the same folder and two minutes of creation.

Prints counts and field names only, never titles or messages. Details (ids
only) go to /tmp/fed-probe-out.json.
"""

import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ENGINE / "bin"))

import front_end  # noqa: E402
import instance  # noqa: E402
import oc_service  # noqa: E402

OPENCODE = Path.home() / ".local/opt/opencode/2.2.7/bin/opencode"
PORT = 4196
WINDOW = 120.0
out: dict = {}


def probe_tick() -> None:
    home = Path(tempfile.mkdtemp(prefix="fed-probe-home."))
    (home / ".config/retinue").mkdir(parents=True)
    (home / ".config/retinue/instance").symlink_to(ENGINE / "instance.example")
    config = home / "opencode.json"
    config.write_text(json.dumps({"plugins": [str(ENGINE / "opencode")]}))
    password = secrets.token_urlsafe(24)
    env = {**os.environ, "HOME": str(home), "OPENCODE_CONFIG": str(config),
           oc_service.PASSWORD_VAR: password}  # fmt: skip
    log = open(home / "serve.log", "w")
    server = subprocess.Popen(
        [str(OPENCODE), "serve", "--hostname", "127.0.0.1", "--port", str(PORT)],
        cwd=home, env=env, stdout=log, stderr=subprocess.STDOUT,
    )  # fmt: skip
    store = home / ".local/state/retinue/mailbox.sqlite3"
    client = oc_service.ServerClient("127.0.0.1", PORT, password)
    steps = {}
    try:
        time.sleep(35)
        steps["no request"] = store.exists()
        if not store.exists():
            try:
                client.list_sessions()
                steps["list ok"] = True
            except Exception as exc:  # noqa: BLE001
                steps["list ok"] = f"failed: {exc}"
            time.sleep(35)
            steps["after a session list"] = store.exists()
        if not store.exists():
            try:
                status, _ = client._call(
                    "POST", "/api/session",
                    {"title": "probe", "location": {"directory": str(home)}},
                )  # fmt: skip
                steps["create status"] = status
            except Exception as exc:  # noqa: BLE001
                steps["create status"] = f"failed: {exc}"
            time.sleep(35)
            steps["after a session was created"] = store.exists()
    finally:
        server.terminate()
        server.wait(timeout=10)
        log.close()
    steps["serve.log tail"] = (home / "serve.log").read_text()[-600:]
    out["1.1"] = steps
    print("1.1 tick ran:", {k: v for k, v in steps.items() if k != "serve.log tail"})


def epoch(value) -> float | None:
    if isinstance(value, (int, float)):
        return value / 1000.0 if value > 1e11 else float(value)
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def as_list(payload) -> list:
    if isinstance(payload, list):
        return payload
    for key in ("threads", "projects", "data", "items"):
        if isinstance(payload, dict) and isinstance(payload.get(key), list):
            return payload[key]
    return []


def probe_match() -> None:
    t3 = front_end.T3Code.installed(Path(instance.current().home))
    threads = as_list(json.loads(t3._call(["thread", "list", "--json"], timeout=30)))
    try:
        projects = as_list(json.loads(t3._call(["project", "list", "--json"], timeout=30)))
    except Exception as exc:  # noqa: BLE001
        projects, out["project list"] = [], str(exc)[:200]
    sessions = oc_service.server_client().list_sessions()
    out["thread keys"] = sorted({k for t in threads for k in t})
    out["project keys"] = sorted({k for p in projects for k in p})
    out["session keys"] = sorted({k for s in sessions for k in s})
    print("thread keys:", out["thread keys"])
    print("project keys:", out["project keys"])
    print("session keys:", out["session keys"])

    folder_of = {}
    for p in projects:
        pid = p.get("id") or p.get("projectId")
        folder = next((p.get(k) for k in ("workspaceRoot", "root", "path", "cwd",
                                         "directory") if p.get(k)), None)  # fmt: skip
        if pid and folder:
            folder_of[pid] = str(folder)

    def thread_folder(t):
        for k in ("worktreePath", "cwd", "directory", "workspaceRoot"):
            if t.get(k):
                return str(t[k])
        return folder_of.get(t.get("projectId"))

    def s_folder(s):
        return str((s.get("location") or {}).get("directory") or s.get("directory") or "")

    def s_model(s):
        m = s.get("model") or {}
        return str(m.get("modelID") or m.get("id") or m) if isinstance(m, dict) else str(m)

    known = set(front_end._read_threads().values())
    tally = {"threads": 0, "known": 0, "no folder": 0,
             "title": {"one": 0, "none": 0, "several": 0},
             "model": {"one": 0, "none": 0, "several": 0}}  # fmt: skip
    rows = []
    for t in threads:
        if "opencode" not in str(t.get("providerInstanceId", "opencode")):
            continue
        tally["threads"] += 1
        tid = t.get("threadId") or t.get("id")
        if tid in known:
            tally["known"] += 1
        folder, created = thread_folder(t), epoch(t.get("createdAt"))
        if not folder or created is None:
            tally["no folder"] += 1
            continue
        near = [s for s in sessions if s_folder(s) == folder
                and abs((epoch((s.get("time") or {}).get("created")) or 0) - created) <= WINDOW]  # fmt: skip
        by_title = [s for s in near if s.get("title") == t.get("title")]
        model = str(t.get("model") or "").split("/")[-1]
        by_model = [s for s in near if model and s_model(s).endswith(model)]
        for name, found in (("title", by_title), ("model", by_model)):
            tally[name]["one" if len(found) == 1 else "none" if not found else "several"] += 1
        rows.append({"thread": tid, "known": tid in known,
                     "title": [s.get("id") for s in by_title],
                     "model": [s.get("id") for s in by_model]})  # fmt: skip
    out["1.2"] = {"tally": tally, "rows": rows}
    print("1.2 matches:", tally)


if __name__ == "__main__":
    for name, step in (("1.1", probe_tick), ("1.2", probe_match)):
        try:
            step()
        except Exception as exc:  # noqa: BLE001
            out[f"{name} error"] = f"{type(exc).__name__}: {exc}"[:300]
            print(f"{name} failed: {out[f'{name} error']}")
    Path("/tmp/fed-probe-out.json").write_text(json.dumps(out, indent=1))
    print("details: /tmp/fed-probe-out.json")
