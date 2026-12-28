# ----------------------------------------------------------------------------
#  FILE     mail_deliver.py
#  PURPOSE  One delivery tick on the host: wake or open threads for agent mail.
#  PART OF  retinue
#  CREATED  2026-12-28
# ----------------------------------------------------------------------------
#  WHY      The front-end stops an idle OpenCode, and the plugin's own tick
#           stops with it (est-6 D3). A user timer runs this instead; the
#           front-end's login stays outside every box.
#  READ     The mailbox decides who gets a turn, exactly as for the plugin;
#           this only carries it out, from the session records.
#  GOTCHA   Not to run while the plugin still delivers (est-6 4.1 switches).
#           The front-end is checked first: asking the mailbox records wakes.
# ----------------------------------------------------------------------------
"""Deliver agent mail through the front-end's threads.

Usage:
    python3 bin/mail_deliver.py run     # one tick
    python3 bin/mail_deliver.py units   # print the user units, install nothing
"""

import argparse
import json
import logging
import mailbox
import secrets
import subprocess
import sys
import time
from pathlib import Path

import front_end
import instance
import product
import session_records

logger = logging.getLogger("mail_deliver")

SPAWN = Path(__file__).resolve().parent / "spawn.py"
RECORD_WAIT_SECONDS = 60
COMMAND_SECONDS = 60


def live_sessions(loaded, now: float) -> list:
    return [
        {
            "session": r["session"],
            "directory": r["folder"],
            "updated": r["updated"],
            "busy": r["busy"],
        }
        for r in session_records.read_all(loaded)
        if now - r.get("updated", 0) <= mailbox.LIVE_SECONDS
    ]


def _spawn(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SPAWN), *args],
        capture_output=True,
        text=True,
        timeout=COMMAND_SECONDS,
        check=False,
    )


def open_thread(loaded, t3, item: dict) -> tuple:
    """Open the mail session `item` asks for: (session id, None) or (None, why)."""
    done = _spawn(
        "plan", item["home"], f"mail t-{item['thread']}",
        "--mail", str(item["thread"]), "--sender", item["sender"],
    )  # fmt: skip
    try:
        plan = json.loads(done.stdout)
    except ValueError:
        return None, f"no plan: {done.stderr.strip()[:200]}"
    if not plan.get("allowed"):
        return None, str(plan.get("reason") or "the plan was refused")
    name = plan.get("name") or f"{item['agent']}: mail t-{item['thread']}"
    folder = plan.get("directory") or item["home"]
    mark = secrets.token_hex(8)
    text = f"{session_records.mark_line(mark)}\n{mailbox.defuse(item['text'])}"
    try:
        thread, session = t3.start(Path(folder), name, plan.get("model") or "", text)
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
        return None, f"thread start failed: {exc}"
    deadline = time.time() + RECORD_WAIT_SECONDS
    while session is None:
        session = session_records.session_of_mark(loaded, mark)
        if session is None:
            if time.time() >= deadline:
                # It may still run: opening again would run the task twice.
                return None, f"thread {thread} started but left no session record"
            time.sleep(0.5)
    front_end.bind(session, thread)
    flags = [
        arg
        for key in ("provider", "model", "agent", "org")
        if plan.get(key)
        for arg in (f"--{key}", str(plan[key]))
    ]
    written = _spawn(
        "record", session, "--name", name, "--cwd", folder, *flags,
        "--mail-thread", str(item["thread"]),
    )  # fmt: skip
    if written.returncode != 0:
        logger.warning("Session %s is not in the registry: %s", session, written.stderr)
    return session, None


def tick(loaded, store, t3, now: float | None = None) -> dict:
    """One delivery.

    Raises:
        RuntimeError: the front-end can't take turns; nothing was recorded.
    """
    unhealthy = t3.health()
    if unhealthy:
        raise RuntimeError(unhealthy)
    live = live_sessions(loaded, time.time() if now is None else now)
    pending = mailbox.handle(
        store, {"op": "pending", "live": live, "threaded_only": True}
    )
    if pending.get("error"):
        raise RuntimeError(pending["error"])
    done = {"sent": [], "opened": [], "failed": []}
    for wake in pending.get("wakes", []):
        try:
            t3.send(wake["front_end_thread"], mailbox.defuse(wake["text"]))
        except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
            logger.warning("m-%s not sent: %s", wake["message"], exc)
            mailbox.handle(store, {"op": "wake-failed", "message": wake["message"]})
            done["failed"].append(wake["message"])
        else:
            done["sent"].append(wake["message"])
    for item in pending.get("opens", []):
        session, reason = open_thread(loaded, t3, item)
        answer = (
            {"op": "opened", "session": session}
            if session
            else {"op": "open-refused", "reason": reason}
        )
        mailbox.handle(store, {**answer, "message": item["message"]})
        done["opened" if session else "failed"].append(item["message"])
    return done


def units(script: Path, prefix: str, database: Path) -> dict:
    """The user units by file name: a timer, and a path unit for fresh mail."""
    name = f"{prefix}-mail"
    return {
        f"{name}.service": (
            "[Unit]\nDescription=Deliver agent mail\n\n[Service]\nType=oneshot\n"
            "Environment=PATH=%h/.local/bin:/usr/bin:/bin\n"
            f"ExecStart=/usr/bin/python3 {script} run\n"
        ),
        f"{name}.timer": (
            "[Unit]\nDescription=Deliver agent mail\n\n[Timer]\nOnBootSec=1min\n"
            f"OnUnitInactiveSec=30s\nUnit={name}.service\n\n"
            "[Install]\nWantedBy=timers.target\n"
        ),
        f"{name}.path": (
            "[Unit]\nDescription=Deliver agent mail when it arrives\n\n[Path]\n"
            f"PathModified={database}-wal\nUnit={name}.service\n\n"
            "[Install]\nWantedBy=paths.target\n"
        ),
    }


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="mail_deliver.py")
    parser.add_argument("action", choices=("run", "units"))
    args = parser.parse_args(argv)
    loaded = instance.current_or_exit()
    if args.action == "units":
        found = units(Path(__file__), loaded.unit_prefix(), mailbox.MAILBOX_FILE)
        for name, text in found.items():
            print(f"# {name}\n{text}")
        return 0
    store = mailbox.Store(
        mailbox.MAILBOX_FILE, mailbox.load_actors(), notifier=mailbox.notify_operator
    )
    store.gate_state = product.state_dir()
    try:
        done = tick(loaded, store, front_end.T3Code.installed(loaded.home))
    except RuntimeError as exc:
        logger.error("nothing delivered: %s", exc)
        return 1
    finally:
        store.close()
    if any(done.values()):
        logger.info("%s", done)
    return 0


if __name__ == "__main__":
    sys.exit(main())
