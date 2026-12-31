# ----------------------------------------------------------------------------
#  FILE     front_end.py
#  PURPOSE  The one seam that opens a retinue session: as a front-end thread.
#  PART OF  retinue
#  CREATED  2026-11-28
# ----------------------------------------------------------------------------
#  WHY      T3 Code manages the only OpenCode server and shows only the
#           threads it started. Opening through its host CLI makes every
#           retinue session a thread on the desktop and the phone.
#  READ     `open_managed()` opens, `send_managed()` gives a turn,
#           `close_managed()` forgets. None changes what a session may do.
#  GOTCHA   The gate refuses the front-end CLI in every tool call. It runs
#           here only, inside engine scripts whose arguments are already
#           policy-checked (plan, roster, budget); no model chooses them.
#  GOTCHA   Probed on 0.1.13: `thread start --json` names the thread only,
#           hence the mark; T3 Code runs a thread at the root of the project
#           that holds the path, so the folder is added as its own project
#           first (else a repo or worktree runs in its parent); the CLI has no
#           verb to stop or delete a thread, so close leaves it in T3 Code.
# ----------------------------------------------------------------------------

import json
import logging
import secrets
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import product

logger = logging.getLogger("front_end")

T3CODE = "t3code"
KNOWN = (T3CODE,)
STATE_DIR = product.state_dir() / "front-end"
# session id -> thread id, for close. Written only here.
THREADS_FILE = STATE_DIR / "threads.json"
START_TIMEOUT_SECONDS = 30
RULES_HEADING = "## Folder rules (this folder has no AGENTS.md)"

Run = Callable[..., subprocess.CompletedProcess]


@dataclass(frozen=True)
class Opened:
    session_id: str
    thread_id: str


# --[ 1. configuration ]-------------------------------------------------------


def configured(data: dict | None) -> str | None:
    """The instance's front-end name, or None. An unknown name is None."""
    name = (data or {}).get("front_end")
    if name in (None, "", "none"):
        return None
    if name not in KNOWN:
        logger.warning("Unknown front_end %r in instance.json; ignored", name)
        return None
    return name


def pinned_version(instance_home: Path | None) -> str | None:
    if instance_home is None:
        return None
    pin = Path(instance_home) / "services" / T3CODE / "version"
    return pin.read_text().strip() if pin.is_file() else None


# --[ 2. the T3 Code client ]--------------------------------------------------


def find_session_id(value) -> str | None:
    """The first OpenCode session id anywhere in a JSON value."""
    if isinstance(value, str):
        return value if value.startswith("ses_") and value[4:].isalnum() else None
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            found = find_session_id(item)
            if found:
                return found
    return None


def thread_id_of(payload: dict) -> str | None:
    for key in ("threadId", "thread_id", "id"):
        if isinstance(payload.get(key), str) and payload[key]:
            return payload[key]
    thread = payload.get("thread")
    if isinstance(thread, dict):
        return thread_id_of(thread)
    return None


class T3Code:
    """T3 Code's host CLI, at a pinned version, run with no shell."""

    def __init__(self, binary: str | None, pin: str | None, run: Run = subprocess.run):
        self.binary, self.pin, self.run = binary, pin, run

    @classmethod
    def installed(
        cls, instance_home: Path | None, run: Run = subprocess.run
    ) -> "T3Code":
        return cls(shutil.which("t3"), pinned_version(instance_home), run)

    def _call(self, args: list, stdin: str = "", timeout: float = 10) -> str:
        done = self.run(
            [self.binary, *args],
            input=stdin,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if done.returncode != 0:
            raise RuntimeError(f"t3 {' '.join(args[:2])} exited {done.returncode}: "
                               f"{(done.stderr or '').strip()[:200]}")  # fmt: skip
        return done.stdout

    def health(self) -> str | None:
        """Why the front-end can't open now, or None when it can."""
        if not self.binary:
            return "t3 is not installed"
        if not self.pin:
            return "no pinned T3 Code version in the instance"
        try:
            version = self._call(["--version"]).strip()
        except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
            return f"t3 does not answer ({exc})"
        if self.pin not in version:
            return f"t3 is {version or 'unknown'}, pinned {self.pin}"
        return None

    def start(self, cwd: Path, name: str, model: str, text: str) -> tuple:
        """Start a thread; return (thread id, session id or None).

        The folder is added as its own project first: T3 Code runs a thread
        at the root of the project that holds the path, so a repo inside a
        project's folder would run there, with no agent and no mailbox.
        """
        args = ["thread", "start", str(cwd), "-", "--title", name,
                "--provider", "opencode", "--model", model, "--json"]  # fmt: skip
        try:
            self._call(["project", "add", str(cwd), "--title", Path(cwd).name])
        except RuntimeError as exc:
            # Most likely already a project; the start below still checks.
            logger.info("project add for %s: %s", cwd, exc)
        out = self._call(args, stdin=text, timeout=START_TIMEOUT_SECONDS)
        payload = json.loads(out or "{}")
        if not isinstance(payload, dict):
            raise RuntimeError(  # noqa: TRY004, the caller reports a RuntimeError
                "t3 thread start printed no JSON object"
            )
        thread = thread_id_of(payload)
        if not thread:
            raise RuntimeError("t3 thread start named no thread")
        return thread, find_session_id(payload)

    def send(self, thread_id: str, text: str) -> None:
        """Give a thread its next turn; a busy one queues it (probe 1.4)."""
        self._call(["thread", "send", thread_id, "-", "--json"],
                   stdin=text, timeout=START_TIMEOUT_SECONDS)  # fmt: skip


# --[ 3. state ]---------------------------------------------------------------


def _read_threads() -> dict:
    try:
        return json.loads(THREADS_FILE.read_text())
    except (OSError, ValueError):
        return {}


def _write_threads(threads: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    THREADS_FILE.write_text(json.dumps(threads, indent=2) + "\n")


def thread_of(session_id: str) -> str | None:
    return _read_threads().get(session_id)


def bind(session_id: str, thread_id: str) -> None:
    threads = _read_threads()
    threads[session_id] = thread_id
    _write_threads(threads)


# --[ 4. the seam ]------------------------------------------------------------
#
# The front-end runs OpenCode, so a session is found by the mark its first
# message carries, in the records the plugin writes. No fallback: a failure is
# the caller's to report.


RECORD_WAIT_SECONDS = 60


def first_message(text: str, instructions: str | None) -> str:
    """`thread start` has no instructions field: they lead the message."""
    if instructions is None:
        return text
    return f"{RULES_HEADING}\n\n{instructions}\n\n---\n\n{text}"


def open_managed(
    loaded,
    cwd: Path,
    name: str,
    model: str,
    text: str,
    instructions: str | None = None,
    t3: "T3Code | None" = None,
    wait_seconds: float = RECORD_WAIT_SECONDS,
) -> Opened:
    """Open a session as a thread.

    Raises:
        RuntimeError: the front-end can't open, or the thread started and no
            record of its session appeared (it may still be running).
    """
    import session_records

    t3 = t3 or T3Code.installed(loaded.home)
    unhealthy = t3.health()
    if unhealthy:
        raise RuntimeError(unhealthy)
    mark = secrets.token_hex(8)
    body = f"{session_records.mark_line(mark)}\n{first_message(text, instructions)}"
    try:
        thread, session_id = t3.start(cwd, name, model, body)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"thread start failed: {exc}") from exc
    deadline = time.time() + wait_seconds
    while session_id is None:
        session_id = session_records.session_of_mark(loaded, mark)
        if session_id is None:
            if time.time() >= deadline:
                raise RuntimeError(
                    f"thread {thread} started but left no session record"
                )
            time.sleep(0.5)
    bind(session_id, thread)
    return Opened(session_id, thread)


def send_managed(session_id: str, text: str, t3: "T3Code") -> None:
    """Give a session its next turn.

    Raises:
        RuntimeError: no thread is known for it, or the front-end refused.
    """
    thread = thread_of(session_id)
    if thread is None:
        raise RuntimeError(f"no thread is known for {session_id}")
    try:
        t3.send(thread, text)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"thread send failed: {exc}") from exc


def close_managed(loaded, session_id: str) -> str | None:
    """Drop a session from the engine's records; say what is left to do."""
    import session_records

    session_records.close(loaded, session_id)
    return close_thread(session_id)


def close_thread(session_id: str) -> str | None:
    """Forget the thread of a session, if it has one; say what is left.

    T3 Code 0.1.13 has no CLI verb to stop or delete a thread: the caller
    removes the session, and the thread stays for the operator to archive.
    """
    threads = _read_threads()
    thread = threads.pop(session_id, None)
    if thread is None:
        return None
    _write_threads(threads)
    return f"thread {thread} stays in T3 Code; archive it there"
