#!/usr/bin/env python3
"""Spike 1.2 and 1.4 against a scratch front-end. The operator runs it.

1.2: a thread's first message carries a mark, and the plugin's record ties the
thread to its OpenCode session. 1.4: once the front-end has stopped that
OpenCode, a host service wakes the thread and the agent keeps its context.

It only ever talks to the server in the scratch base folder.
"""

import os
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ENGINE / "bin"))

import front_end
import session_records

BASE = Path("/tmp/t3-spike")
FOLDER = Path.home() / "repo/jairoegc/retinue-pets"
MODEL = "claude-agent/haiku"
IDLE_STOP_SECONDS = 900
ANSWER_SECONDS = 180


def client() -> front_end.T3Code:
    binary = shutil.which("t3")
    if not binary:
        sys.exit(f"FAIL: t3 is not on PATH ({os.environ.get('PATH')})")
    done = subprocess.run(
        [binary, "--version"], capture_output=True, text=True, check=True
    )
    # No pin of its own: the instance may not have one yet.
    return front_end.T3Code(binary, done.stdout.strip())


def record_of(loaded, session: str) -> dict:
    for record in session_records.read_all(loaded):
        if record["session"] == session:
            return record
    return {}


def wait_for(what: str, seconds: int, ready):
    deadline = time.time() + seconds
    while time.time() < deadline:
        found = ready()
        if found:
            return found
        time.sleep(5)
    sys.exit(f"FAIL: {what} after {seconds} s")


def forget(loaded, session: str) -> None:
    session_records.close(loaded, session)
    threads = front_end._read_threads()
    threads.pop(session, None)
    front_end._write_threads(threads)


def rehearse(loaded) -> None:
    t3 = client()
    number = random.randint(1000, 9000)
    opened = front_end.open_managed(
        loaded,
        FOLDER,
        "rehearsal",
        MODEL,
        f"Remember the number {number}. Reply only: ok",
        t3=t3,
        wait_seconds=ANSWER_SECONDS,
    )
    session, thread = opened.session_id, opened.thread_id
    print(f"PASS 1.2: thread {thread} is session {session}")
    try:
        first = wait_for(
            "the first turn did not finish",
            ANSWER_SECONDS,
            lambda: (r := record_of(loaded, session)) and not r["busy"] and r,
        )
        pid = first["pid"]
        print(f"waiting for the front-end to stop OpenCode (pid {pid})...")
        wait_for(
            "OpenCode was not stopped",
            IDLE_STOP_SECONDS,
            lambda: not Path(f"/proc/{pid}").exists(),
        )
        print("stopped; waking it from a host service")
        subprocess.run(
            ["systemd-run", "--user", "--wait", "--pipe", "--quiet", "--collect",
             f"--setenv=T3CODE_HOME={BASE}",
             # The PATH of the delivery units (mail_deliver.units).
             f"--setenv=PATH={Path.home()}/.local/bin:/usr/bin:/bin", sys.executable,
             str(Path(__file__).resolve()), "--send", session],
            check=True,
        )  # fmt: skip
        wait_for(
            "no new OpenCode finished the turn",
            ANSWER_SECONDS,
            lambda: (
                (r := record_of(loaded, session)) and r["pid"] != pid and not r["busy"]
            ),
        )
        shown = subprocess.run(
            [t3.binary, "thread", "show", thread, "--messages", "2"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        print(shown)
        kept = str(number + 1) in shown
        print(f"{'PASS' if kept else 'FAIL'} 1.4: expected {number + 1} in the answer")
    finally:
        forget(loaded, session)


def main() -> None:
    os.environ["T3CODE_HOME"] = str(BASE)
    if not BASE.is_dir():
        sys.exit(f"{BASE} does not exist: start the scratch front-end first")
    if sys.argv[1:2] == ["--send"]:
        front_end.send_managed(
            sys.argv[2], "Reply only the number I gave you, plus one.", client()
        )
        return
    rehearse(session_records.instance.current())


if __name__ == "__main__":
    main()
