# ----------------------------------------------------------------------------
#  FILE     front_end.py
#  PURPOSE  The one seam that opens a retinue session: as a front-end thread
#           when the instance names a healthy front-end, else directly on the
#           OpenCode server.
#  PART OF  retinue
#  CREATED  2026-11-28
# ----------------------------------------------------------------------------
#  WHY      T3 Code shows only the threads it started. Opening through its
#           host CLI makes every retinue session a thread on the desktop and
#           the phone, on the same gated server (change t3code-front-end).
#  READ     `open_session()` is the only entry. It never changes what a
#           session may do: the gate sees the same folder, model and text
#           either way. Any doubt about the front-end means the direct path.
#  GOTCHA   The gate refuses the front-end CLI in every tool call. It runs
#           here only, inside engine scripts whose arguments are already
#           policy-checked (plan, roster, budget); no model chooses them.
#  GOTCHA   Probed on 0.1.13 (tasks 1.3, 1.5): `thread start --json` names
#           the thread only, so the session is found on the server by title
#           and folder; a folder outside every T3 Code project is added as
#           one first, and so is a linked git worktree (else the thread runs
#           in the main checkout); the CLI has no verb to stop or delete a thread, so
#           close removes the session and the thread stays in T3 Code.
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
# One line per open that went direct although a front-end is named.
FALLBACKS_FILE = STATE_DIR / "fallbacks.jsonl"
LAST_FAILURE_FILE = STATE_DIR / "last-failure"
COOLDOWN_SECONDS = 60
START_TIMEOUT_SECONDS = 30
LOOKUP_WINDOW_SECONDS = 30
RULES_HEADING = "## Folder rules (this folder has no AGENTS.md)"
# What `thread start` says when no project holds the folder (0.1.13).
NO_PROJECT = "No T3 Code project matches"

Run = Callable[..., subprocess.CompletedProcess]


@dataclass(frozen=True)
class Opened:
    session_id: str
    via: str  # "t3code" or "server"
    thread_id: str | None = None
    reason: str = ""


# --[ 1. configuration ]-------------------------------------------------------


def configured(data: dict | None) -> str | None:
    """The instance's front-end name, or None. An unknown name is None."""
    name = (data or {}).get("front_end")
    if name in (None, "", "none"):
        return None
    if name not in KNOWN:
        logger.warning("Unknown front_end %r in instance.json; opening direct", name)
        return None
    return name


def pinned_version(instance_home: Path | None) -> str | None:
    if instance_home is None:
        return None
    pin = Path(instance_home) / "services" / T3CODE / "version"
    return pin.read_text().strip() if pin.is_file() else None


def managed(data: dict | None) -> bool:
    """True when the front-end runs OpenCode and we run no server (est-6)."""
    block = (data or {}).get("opencode") or {}
    return configured(data) is not None and block.get("managed_by") == "front-end"


# --[ 2. the T3 Code client ]--------------------------------------------------


def linked_worktree(cwd: Path) -> bool:
    """True when `cwd` is the root of a linked git worktree.

    Its `.git` is a file pointing into the main repository's
    `.git/worktrees/`; a submodule's points into `.git/modules/` instead.
    """
    try:
        head = (Path(cwd) / ".git").read_text(errors="replace")
    except OSError:  # no .git, or a directory: a main checkout
        return False
    return head.startswith("gitdir:") and "/worktrees/" in head.replace("\\", "/")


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

        A folder in no T3 Code project is added as one, then started once
        more; nothing was created by the refused start. A linked git
        worktree is added as its own project first: 0.1.13 maps a worktree
        path to its main checkout's project (upstream PR 30802) and would
        run the thread there, outside the task's worktree.
        """
        args = ["thread", "start", str(cwd), "-", "--title", name,
                "--provider", "opencode", "--model", model, "--json"]  # fmt: skip
        if linked_worktree(cwd):
            try:
                self._call(["project", "add", str(cwd), "--title", Path(cwd).name])
            except RuntimeError as exc:
                # Most likely already a project; the start below still checks.
                logger.info("project add for worktree %s: %s", cwd, exc)
        try:
            out = self._call(args, stdin=text, timeout=START_TIMEOUT_SECONDS)
        except RuntimeError as exc:
            if NO_PROJECT not in str(exc):
                raise
            self._call(["project", "add", str(cwd), "--title", Path(cwd).name])
            out = self._call(args, stdin=text, timeout=START_TIMEOUT_SECONDS)
        payload = json.loads(out or "{}")
        if not isinstance(payload, dict):
            raise RuntimeError(  # noqa: TRY004, the caller falls back on RuntimeError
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


def recent_failure(now: float) -> bool:
    try:
        return now - float(LAST_FAILURE_FILE.read_text()) < COOLDOWN_SECONDS
    except (OSError, ValueError):
        return False


def note_fallback(name: str, reason: str, now: float, failed: bool) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with FALLBACKS_FILE.open("a") as out:
        out.write(json.dumps({"at": now, "name": name, "reason": reason}) + "\n")
    if failed:
        LAST_FAILURE_FILE.write_text(str(now))
    logger.warning("Opening %r directly on the server: %s", name, reason)


def fallbacks_since(since: float) -> list:
    try:
        lines = FALLBACKS_FILE.read_text().splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and float(entry.get("at", 0)) >= since:
            out.append(entry)
    return out


def _records_client(client) -> bool:
    import records_client

    return isinstance(client, records_client.RecordsClient)


# --[ 4. the seam ]------------------------------------------------------------


def first_message(text: str, instructions: str | None) -> str:
    """`thread start` has no instructions field: they lead the message."""
    if instructions is None:
        return text
    return f"{RULES_HEADING}\n\n{instructions}\n\n---\n\n{text}"


def session_by_title(client, name: str, cwd: Path, after: float) -> str | None:
    """The one session titled `name` in `cwd`, created since `after`."""
    deadline = time.time() + LOOKUP_WINDOW_SECONDS
    while True:
        found = [
            s.get("id")
            for s in client.list_sessions()
            if s.get("title") == name
            and str((s.get("location") or {}).get("directory") or "") == str(cwd)
            and ((s.get("time") or {}).get("created") or 0) / 1000.0 >= after - 1
        ]
        if len(found) == 1:
            return found[0]
        if len(found) > 1 or time.time() >= deadline:
            return None
        time.sleep(0.5)


def start_thread(
    client,
    cwd: Path,
    name: str,
    model: str,
    text: str,
    t3: "T3Code | None",
    now: Callable[[], float] = time.time,
) -> "Opened | str":
    """Open a session as a T3 Code thread; a string is why to go direct.

    The text is the whole first message (instructions already led in).
    Raises RuntimeError when the thread started but its session was not
    found: going direct then would run the task twice.
    """
    if _records_client(client):
        # No server to fall back to: a failure is the caller's to report.
        return open_managed(client.loaded, cwd, name, model, text, t3=t3)
    if recent_failure(now()):
        return "the front-end failed less than a minute ago"
    if t3 is None:
        return "no front-end client"
    unhealthy = t3.health()
    if unhealthy:
        _note_failure(now())
        return unhealthy
    started = now()
    try:
        thread, session_id = t3.start(cwd, name, model, text)
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
        _note_failure(now())
        return f"thread start failed: {exc}"
    if session_id is None:
        try:
            session_id = session_by_title(client, name, cwd, started)
        except RuntimeError as exc:
            logger.warning("Session lookup for %r failed: %s", name, exc)
        if session_id is None:
            # The thread is running and cannot be stopped from the CLI: a
            # direct session now would run the same task twice.
            note_fallback(name, "the thread's session could not be found", now(), True)
            raise RuntimeError(
                f"T3 Code thread {thread} started, but its session was not found "
                "on the server; follow it in T3 Code"
            )
    threads = _read_threads()
    threads[session_id] = thread
    _write_threads(threads)
    logger.info("Opened %r as T3 Code thread %s (%s)", name, thread, session_id)
    return Opened(session_id, T3CODE, thread, "")


def _note_failure(at: float) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    LAST_FAILURE_FILE.write_text(str(at))


def open_session(
    front_end: str | None,
    client,
    cwd: Path,
    name: str,
    model: str,
    text: str,
    instructions: str | None,
    t3: "T3Code | None" = None,
    now: Callable[[], float] = time.time,
) -> Opened:
    """Open a session through the front-end, or directly on the server.

    `client` is the server's `oc_service.ServerClient`. Errors from the
    direct path propagate (RuntimeError); front-end errors only fall back.
    """

    def direct(reason: str) -> Opened:
        if front_end is not None:
            note_fallback(name, reason, now(), False)
        session_id = client.open_session(
            name, cwd, model, text, instructions=instructions
        )
        return Opened(session_id, "server", None, reason)

    if front_end is None or _records_client(client):
        # A records client opens a thread itself, rules included.
        return (
            direct("")
            if front_end is None
            else open_managed(client.loaded, cwd, name, model, text, instructions, t3)
        )
    got = start_thread(
        client, cwd, name, model, first_message(text, instructions), t3, now
    )
    if isinstance(got, str):
        return direct(got)
    return got


# --[ 5. the same, with no server of our own (est-6) ]--------------------------
#
# The front-end runs OpenCode, so a session is found by the mark its first
# message carries, in the records the plugin writes. No fallback: a failure is
# the caller's to report.

RECORD_WAIT_SECONDS = 60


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
    return Opened(session_id, T3CODE, thread)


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
