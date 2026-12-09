# ----------------------------------------------------------------------------
#  FILE     notify.py
#  PURPOSE  Tell the operator something happened: ntfy, email, Home Assistant.
#  PART OF  retinue
#  CREATED  2026-12-02
# ----------------------------------------------------------------------------
#  WHY      One notifier any harness and any engine path can call
#           (self-notify D1). The gate lets `send` through freely because
#           the caller cannot choose where it goes: every destination comes
#           from the instance's `notify` key and the operator's secrets file
#           (D2, D6), and the content rule is enforced here, not by the
#           caller (D3).
#  READ     send       --level --kind --id --verdict --agent --title --body
#                      --link; nothing else is accepted.
#           test <ch>  one fixed message to one channel, ignoring level,
#                      rate and dedupe; for the operator after setup.
#           status     the recent attempts (no bodies).
#           channels   the configured channels and their levels (no secrets).
#  READ     Settings: instance.json `notify` (channels, approvals, rate).
#           Secrets: ~/.secrets/retinue/notify.conf, INI, one section per
#           channel; refused unless group and others are denied. The
#           RETINUE_NOTIFY_SECRETS variable points elsewhere, for tests only.
#  READ     Exit: 0 when a channel sent; 3 when nothing failed but nothing
#           went out (deduped, limited, below every channel's level); 1 when
#           no channel is configured or every attempt failed; 2 on a usage
#           or configuration error (unknown flag, loose secrets file).
#  GOTCHA   Output and the attempt record carry the channel, the outcome and
#           an exception TYPE only: never a secret, a server's answer, or the
#           message text. Never print str(exc) here.
#  GOTCHA   The engine records no default data class per org. The content
#           rule uses `personal` for the org `agents` and `internal` for any
#           other org (D3); an org that cannot be resolved gets pointers
#           only. `notify.approvals.*` covers every org without its own
#           entry; a named entry wins, so one org can stay pointers-only.
#           `secret` is never sent, whatever the approvals say.
#  GOTCHA   --link is kept only when it is under the OpenCode server's URL
#           (oc_service.server_url()); anything else is dropped and the drop
#           recorded, so a caller cannot point the Click elsewhere.
#  READ     Engine code calls notify() (in process, outcome for the run
#           record) or spawn_send() (detached), never main(). Session links
#           come from the optional `notify.link` template ({server},
#           {session}, {directory_b64}); with none, there is no link (D5).
# ----------------------------------------------------------------------------
"""Send a notification to the operator through the configured channels.

Usage:
    python3 bin/notify.py send --level {info,action,alert} [--kind K] [--id ID]
        [--verdict V] [--agent AGENT] [--title T] [--body B] [--link URL]
    python3 bin/notify.py test {ntfy,email,homeassistant}
    python3 bin/notify.py status
    python3 bin/notify.py channels
"""

from __future__ import annotations

import argparse
import base64
import configparser
import json
import os
import re
import stat
import sys
import unicodedata
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import front_end
import instance
import notify_channels
import oc_service
import state_paths
from notify_channels import Rendered

LEVELS = ("info", "action", "alert")
RANK = {level: n for n, level in enumerate(LEVELS)}
CHANNELS = tuple(notify_channels.ADAPTERS)
SECRETS_ENV = "RETINUE_NOTIFY_SECRETS"
DEFAULT_SECRETS = Path.home() / ".secrets" / "retinue" / "notify.conf"
ATTEMPTS = "notify/attempts.jsonl"
TITLE_MAX = 80
BODY_MAX = 300
TOKEN_MAX = 64
DEFAULT_PER_HOUR = 10
DEFAULT_DEDUPE_MINUTES = 10
SECRET_CLASS = "secret"
PERSONAL_ORG = "agents"
# An approvals entry under this name covers every org without its own.
ANY_ORG = "*"
STATUS_LINES = 20
KIND_NAMES = {
    "check": "Check",
    "routine": "Routine",
    "dev-task": "Dev task",
    "devtask": "Dev task",
    "escalation": "Escalation",
    "blocker": "Blocker",
    "brief": "Brief",
    "test": "Test",
}
# What a pointer may hold: ids, verdicts, agent ids. Anything else is
# dropped, so a pointer cannot smuggle free text past the content rule.
TOKEN_CHARS = re.compile(r"[^A-Za-z0-9@._:/+-]")
TEST_TITLE = "Retinue notification test"
TEST_BODY = "This is the fixed test message from notify.py test."
SEND_FLAGS = ("--kind", "--id", "--verdict", "--agent", "--title", "--body", "--link")
STATUS_FIELDS = (
    "time",
    "channel",
    "level",
    "kind",
    "id",
    "verdict",
    "outcome",
    "error",
)

EXIT_SENT, EXIT_FAILED, EXIT_USAGE, EXIT_HELD = 0, 1, 2, 3


class NotifyError(Exception):
    """A configuration problem that stops every send; the message is safe."""


# --[ 1. settings and secrets ]-------------------------------------------------


@dataclass(frozen=True)
class Settings:
    channels: dict  # name -> settings block (only known channel names)
    approvals: dict  # org -> {channel: [classes]}
    per_hour: int
    dedupe_minutes: int

    def enabled(self) -> dict:
        return {n: c for n, c in self.channels.items() if c.get("enabled")}

    def routed(self, level: str) -> list[str]:
        """Enabled channels whose min_level the level meets, in order."""
        return [
            name
            for name, block in self.enabled().items()
            if RANK[level] >= RANK[block.get("min_level", "info")]
        ]


def _positive(value, default: int, key: str) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise NotifyError(f"notify.rate.{key} must be a positive integer")
    return value


def read_settings(data: dict) -> Settings:
    """The `notify` block of instance.json, checked.

    Raises:
        NotifyError: a block has the wrong shape or a min_level is unknown.
    """
    block = data.get("notify") or {}
    if not isinstance(block, dict):
        raise NotifyError("notify must be an object")
    raw = block.get("channels") or {}
    if not isinstance(raw, dict):
        raise NotifyError("notify.channels must be an object")
    channels = {}
    for name, settings in raw.items():
        if name not in CHANNELS:
            raise NotifyError(
                f"notify.channels.{name}: unknown channel ({', '.join(CHANNELS)})"
            )
        if not isinstance(settings, dict):
            raise NotifyError(f"notify.channels.{name} must be an object")
        if settings.get("min_level", "info") not in LEVELS:
            raise NotifyError(
                f"notify.channels.{name}.min_level must be one of {', '.join(LEVELS)}"
            )
        channels[name] = settings
    approvals = block.get("approvals") or {}
    if not isinstance(approvals, dict):
        raise NotifyError("notify.approvals must be an object")
    if not isinstance(block.get("link", ""), str):
        raise NotifyError("notify.link must be a string")
    front = block.get("front_end")
    if front is not None and (
        not isinstance(front, dict)
        or not isinstance(front.get("address"), str)
        or not front["address"].startswith(("http://", "https://"))
        or not isinstance(front.get("environment", ""), str)
    ):
        raise NotifyError(
            "notify.front_end must be an object with an http(s) address and an "
            "environment id"
        )
    rate = block.get("rate") or {}
    if not isinstance(rate, dict):
        raise NotifyError("notify.rate must be an object")
    return Settings(
        channels,
        approvals,
        _positive(rate.get("per_hour"), DEFAULT_PER_HOUR, "per_hour"),
        _positive(rate.get("dedupe_minutes"), DEFAULT_DEDUPE_MINUTES, "dedupe_minutes"),
    )


def secrets_path() -> Path:
    override = os.environ.get(SECRETS_ENV)
    return Path(override) if override else DEFAULT_SECRETS


def secrets_problem(path: Path) -> str | None:
    """Why the secrets file must not be used, or None. Never reads it."""
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        return None
    if stat.S_IMODE(mode) & 0o077:
        return f"{path} is readable by group or others: chmod 0600 {path}"
    return None


def read_secrets(path: Path, channel: str) -> dict:
    """One channel's section of the secrets file; {} when absent.

    Raises:
        NotifyError: the file's mode lets group or others in.
    """
    problem = secrets_problem(path)
    if problem:
        raise NotifyError(problem)
    if not path.exists():
        return {}
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(path)
    except configparser.Error as exc:
        # The exception type only: the parser's message quotes file lines.
        raise NotifyError(f"{path}: {type(exc).__name__}") from None
    return dict(parser[channel]) if parser.has_section(channel) else {}


# --[ 2. content rule ]---------------------------------------------------------


def clean(text: str | None, limit: int, keep_newlines: bool = False) -> str:
    """Strip control and format characters and cap the length."""
    out = []
    for char in text or "":
        if keep_newlines and char == "\n":
            out.append(char)
        elif unicodedata.category(char) in ("Cc", "Cf", "Zl", "Zp"):
            out.append(" " if char in "\t\r\n  " else "")
        else:
            out.append(char)
    result = "".join(out).strip()
    return result if len(result) <= limit else result[: limit - 1].rstrip() + "…"


def token(text: str | None) -> str:
    return TOKEN_CHARS.sub("", text or "")[:TOKEN_MAX]


def default_class(org: str) -> str:
    return "personal" if org == PERSONAL_ORG else "internal"


def body_allowed(settings: Settings, org: str | None, channel: str) -> bool:
    if org is None:
        return False
    data_class = default_class(org)
    if data_class == SECRET_CLASS:
        return False
    # A named entry wins, so one org can be held back after `*` opens the
    # rest; `*` is what covers an org added later (operator, 2026-12-09).
    listed = (settings.approvals.get(org) or {}).get(channel)
    if listed is None:
        listed = (settings.approvals.get(ANY_ORG) or {}).get(channel)
    return isinstance(listed, list) and data_class in listed


def pointer_title(kind: str, agent: str, item: str, verdict: str) -> str:
    name = KIND_NAMES.get(kind, kind.capitalize() if kind else "Notification")
    title = f"{name} from {agent}" if agent else name
    if item:
        title += f", {item}" if agent else f" {item}"
    if verdict:
        title += f": {verdict}"
    return title


def _under(link: str, base: str | None) -> bool:
    if not link or not base:
        return False
    base = base.rstrip("/")
    return link == base or link.startswith(base + "/")


def front_end_address(data) -> str | None:
    """The front-end's address from the operator's `notify.front_end`, or None."""
    block = (
        (data.get("notify") or {}).get("front_end") if isinstance(data, dict) else None
    )
    address = block.get("address") if isinstance(block, dict) else None
    if isinstance(address, str) and address.startswith(("http://", "https://")):
        return address.rstrip("/")
    return None


def link_ok(link: str, server: str | None, data=None) -> bool:
    """A link is kept only under the OpenCode server's URL or the front-end's
    operator-set address (front-end-delivery D5)."""
    return _under(link, server) or _under(link, front_end_address(data))


def web_thread_id(thread: str) -> str:
    """The front-end's own thread id: the CLI's `<provider>:<uuid>` loses its
    prefix in the web route, which shows the bare uuid."""
    return thread.split(":", 1)[1] if ":" in thread else thread


def front_end_link(data, session: str) -> str:
    """The session's front-end thread, or the front-end itself when the thread
    is unknown; "" when no front-end address is set."""
    address = front_end_address(data)
    if address is None:
        return ""
    block = data["notify"]["front_end"]
    environment = block.get("environment") or ""
    thread = front_end.thread_of(session) if session else None
    if not thread or not environment:
        return address
    return (
        f"{address}/{urllib.parse.quote(environment, safe='')}"
        f"/{urllib.parse.quote(web_thread_id(thread), safe='')}"
    )


def caller_org(loaded: instance.Instance | None, agent: str, cwd: Path) -> str | None:
    """The org whose content this is: the roster's agent, else the folder's."""
    if loaded is None:
        return None
    try:
        folder = loaded.org_of(cwd)
    except (OSError, instance.InstanceError):
        folder = None
    if agent and agent in loaded.roster.get("agents", {}):
        named = agent.rpartition("@")[2]
        # GOTCHA   --agent is the caller's word: a session in one org's folder
        #          naming another org's agent gets pointers only, never the
        #          other org's approval.
        if folder is not None and folder != named:
            return None
        return named
    return folder


@dataclass(frozen=True)
class Event:
    level: str
    kind: str
    id: str
    verdict: str
    agent: str
    title: str
    body: str
    link: str


def render(event: Event, approved: bool, held_back: int) -> Rendered:
    pointers = pointer_title(event.kind, event.agent, event.id, event.verdict)
    title = event.title if approved and event.title else pointers
    suffix = f" ({held_back} held back)" if held_back else ""
    title = clean(title, TITLE_MAX - len(suffix)) + suffix
    return Rendered(
        event.level, event.kind, event.id, event.verdict, event.agent,
        title, event.body if approved else "", event.link,
    )  # fmt: skip


# --[ 3. attempts, rate and dedupe ]--------------------------------------------


def attempts_path(home: Path) -> Path:
    return state_paths.state_path(home, ATTEMPTS)


def read_attempts(path: Path) -> list[dict]:
    records = []
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return []
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def record_attempt(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def _when(record: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(record["time"])
    except (KeyError, TypeError, ValueError):
        return None


def gate_rate(
    records: list[dict], channel: str, event: Event, settings: Settings, now: datetime
) -> tuple[str | None, int]:
    """(None or "deduped"/"limited", how many were held back since the last send)."""
    mine = [
        r for r in records if r.get("channel") == channel and r.get("kind") != "test"
    ]
    sent = [(r, _when(r)) for r in mine if r.get("outcome") == "sent"]
    sent = [(r, t) for r, t in sent if t is not None]
    dedupe_since = now - timedelta(minutes=settings.dedupe_minutes)
    for record, when in sent:
        same = all(
            record.get(k, "") == getattr(event, k) for k in ("kind", "id", "verdict")
        )
        if same and when >= dedupe_since:
            return "deduped", 0
    hour_ago = now - timedelta(hours=1)
    if sum(1 for _, when in sent if when >= hour_ago) >= settings.per_hour:
        return "limited", 0
    held = 0
    for record in reversed(mine):
        if record.get("outcome") == "sent":
            break
        held += record.get("outcome") == "limited"
    return None, held


# --[ 4. delivery ]-------------------------------------------------------------


@dataclass
class Context:
    """What one run needs; tests build their own."""

    home: Path
    data: dict  # instance.json
    loaded: instance.Instance | None
    cwd: Path
    now: Callable[[], datetime]
    server: str | None
    out: Callable[[str], None]


def _attempt(
    ctx: Context, channel: str, event: Event, outcome: str, error: str = "", **extra
) -> None:
    record = {
        "time": ctx.now().isoformat(),
        "channel": channel,
        "level": event.level,
        "kind": event.kind,
        "id": event.id,
        "verdict": event.verdict,
        "outcome": outcome,
        "error": error,
    }
    record.update(extra)
    record_attempt(attempts_path(ctx.home), record)


def deliver(
    ctx: Context,
    channel: str,
    settings: Settings,
    rendered: Rendered,
    event: Event,
    **extra,
) -> bool:
    """Send to one channel and record it; True when it went out."""
    try:
        secrets = read_secrets(secrets_path(), channel)
        notify_channels.ADAPTERS[channel](rendered, settings.channels[channel], secrets)
    except Exception as exc:  # noqa: BLE001 - one channel's failure must not stop the rest
        kind = type(exc).__name__
        ctx.out(f"{channel} failed {kind}")
        _attempt(ctx, channel, event, "failed", kind, **extra)
        return False
    ctx.out(f"{channel} sent")
    _attempt(ctx, channel, event, "sent", **extra)
    return True


def send(ctx: Context, args: argparse.Namespace) -> int:
    settings = read_settings(ctx.data)
    if not settings.enabled():
        ctx.out("not sent: no channel configured")
        return EXIT_FAILED
    # Loose secrets stop every channel, before anything goes out.
    problem = secrets_problem(secrets_path())
    if problem:
        ctx.out(f"not sent: {problem}")
        return EXIT_USAGE
    link = args.link or ""
    if not link and args.kind == "devtask" and args.id:
        session = devtask_session(ctx.home, args.id)
        link = session_link(ctx.data, ctx.server, session) if session else ""
    extra = {}
    if link and not link_ok(link, ctx.server, ctx.data):
        ctx.out("link dropped: not under the OpenCode server's or front-end's URL")
        link, extra = "", {"link_dropped": True}
    event = Event(
        args.level, token(args.kind), token(args.id), token(args.verdict), token(args.agent),
        clean(args.title, TITLE_MAX), clean(args.body, BODY_MAX, keep_newlines=True), link,
    )  # fmt: skip
    routed = settings.routed(event.level)
    if not routed:
        ctx.out(f"not sent: no enabled channel takes level {event.level}")
        return EXIT_HELD
    org = caller_org(ctx.loaded, event.agent, ctx.cwd)
    records = read_attempts(attempts_path(ctx.home))
    sent = failed = 0
    for channel in routed:
        held, held_back = gate_rate(records, channel, event, settings, ctx.now())
        if held:
            ctx.out(f"{channel} {held}")
            _attempt(ctx, channel, event, held, **extra)
            continue
        rendered = render(event, body_allowed(settings, org, channel), held_back)
        if deliver(ctx, channel, settings, rendered, event, **extra):
            sent += 1
        else:
            failed += 1
    if sent:
        return EXIT_SENT
    return EXIT_FAILED if failed else EXIT_HELD


def test_channel(ctx: Context, channel: str) -> int:
    settings = read_settings(ctx.data)
    if channel not in settings.channels:
        ctx.out(f"not sent: {channel} is not in notify.channels")
        return EXIT_FAILED
    problem = secrets_problem(secrets_path())
    if problem:
        ctx.out(f"not sent: {problem}")
        return EXIT_USAGE
    event = Event("info", "test", "", "", "", TEST_TITLE, TEST_BODY, "")
    rendered = render(event, approved=True, held_back=0)
    sent = deliver(ctx, channel, settings, rendered, event)
    return EXIT_SENT if sent else EXIT_FAILED


def status(ctx: Context) -> int:
    records = read_attempts(attempts_path(ctx.home))[-STATUS_LINES:]
    if not records:
        ctx.out("no attempts recorded")
    for r in records:
        fields = [r.get(k, "") for k in STATUS_FIELDS]
        ctx.out(" ".join(str(f) for f in fields if f))
    return EXIT_SENT


def channels(ctx: Context) -> int:
    settings = read_settings(ctx.data)
    if not settings.channels:
        ctx.out("no channel configured")
    for name, block in settings.channels.items():
        state = "enabled" if block.get("enabled") else "disabled"
        ctx.out(f"{name} {state} min_level={block.get('min_level', 'info')}")
    return EXIT_SENT


# --[ 5. engine callers ]-------------------------------------------------------
#
# schedule.py and brief.py notify in process and write the outcome into their
# run record; the mailbox starts `send` detached (spawn_send), because the
# plugin kills `mailbox.py api` after 15 s and one channel may take that long.
# Neither ever raises into the caller.


@dataclass(frozen=True)
class Outcome:
    sent: bool
    note: str  # "sent (ntfy)" or "not sent: <reason>", for the run record


DEVTASKS = "devtasks.json"  # devtask.py's registry; read here, never written


def devtask_session(home: Path, task_id: str) -> str:
    """The session a dev task runs in, from devtask.py's registry, or "".

    A dev task's closing notification runs in its session, which does not
    know its own id (front-end-delivery 5.2). Read only, and never fatal.
    """
    try:
        tasks = json.loads(state_paths.state_path(home, DEVTASKS).read_text())
        entry = tasks.get(task_id) if isinstance(tasks, dict) else None
        session = entry.get("session_id") if isinstance(entry, dict) else None
    except (OSError, ValueError):
        return ""
    return session if isinstance(session, str) else ""


def session_link(data: dict, server: str | None, session: str, directory=None) -> str:
    """The session's link: its front-end thread when `notify.front_end` is set
    (front-end-delivery D5), else the operator's `notify.link` template, or "".

    The server's route format is unconfirmed (self-notify D5): without a
    template there is no link. Plain replacement, not str.format: the
    template is the operator's, but attribute lookups have no place in it.
    """
    front = front_end_link(data, session)
    if front:
        return front
    template = (
        (data.get("notify") or {}).get("link") if isinstance(data, dict) else None
    )
    if not isinstance(template, str) or not template or not server or not session:
        return ""
    encoded = base64.urlsafe_b64encode(str(directory or "").encode()).decode()
    link = (
        template.replace("{server}", server.rstrip("/"))
        .replace("{session}", session)
        .replace("{directory_b64}", encoded.rstrip("="))
    )
    return link if link_ok(link, server) else ""


def summarize(code: int, lines: list[str]) -> str:
    """One line for a run record from send's exit code and output."""
    if code == EXIT_SENT:
        sent = [line.split()[0] for line in lines if line.endswith(" sent")]
        return f"sent ({', '.join(sent)})"
    for line in lines:
        if line.startswith("not sent: "):
            return line
    if code == EXIT_FAILED:
        failed = [line for line in lines if " failed " in line]
        return "not sent: every channel failed" + (
            f" ({'; '.join(failed)})" if failed else ""
        )
    held = [line for line in lines if line.endswith((" deduped", " limited"))]
    return "not sent: held back" + (f" ({'; '.join(held)})" if held else "")


def notify(
    level: str,
    *,
    kind: str = "",
    id: str = "",  # the flag's name
    verdict: str = "",
    agent: str = "",
    title: str = "",
    body: str = "",
    session: str = "",
    directory=None,
    ctx: Context | None = None,
) -> Outcome:
    """Send in process; never raises. The link is built from `session`."""
    lines: list[str] = []
    try:
        if level not in LEVELS:
            return Outcome(False, f"not sent: unknown level {level!r}")
        ctx = replace(ctx or make_context(), out=lines.append)
        args = argparse.Namespace(
            level=level, kind=kind, id=id, verdict=verdict, agent=agent,
            title=title, body=body,
            link=session_link(ctx.data, ctx.server, session, directory),
        )  # fmt: skip
        code = send(ctx, args)
    except (NotifyError, instance.InstanceError, OSError, ValueError) as exc:
        return Outcome(False, f"not sent: {exc}")
    except Exception as exc:  # noqa: BLE001 - a caller's run must carry on
        return Outcome(False, f"not sent: {type(exc).__name__}")
    return Outcome(code == EXIT_SENT, summarize(code, lines))


def command_argv(level: str, **pointers: str) -> list[str]:
    """`send --level L --kind K ...`: the arguments after the script."""
    argv = ["send", "--level", level]
    for flag in SEND_FLAGS:
        value = pointers.get(flag.removeprefix("--"))
        if value:
            argv += [flag, str(value)]
    return argv


def shell_line(argv: list[str]) -> str:
    """A command line for a prompt, quoted for a POSIX shell."""
    import shlex

    return shlex.join(argv)


def prompt_command(level: str, **pointers: str) -> str:
    """The notifier by its absolute path, for a session outside the instance."""
    return shell_line(
        ["python3", str(Path(__file__).resolve()), *command_argv(level, **pointers)]
    )


def send_argv(level: str, **pointers: str) -> list[str]:
    """`python3 <engine>/bin/notify.py send ...` with the given pointers."""
    script = str(Path(__file__).resolve())
    return [sys.executable or "python3", script, *command_argv(level, **pointers)]


def spawn_send(level: str, popen=None, **pointers: str) -> str:
    """Start `send` detached and return at once; never raises.

    Its output is dropped: the attempt record and the doctor's notify area
    are where a failure shows. Returns "started" or "not started: <type>".
    """
    import subprocess

    popen = popen or subprocess.Popen
    try:
        popen(
            send_argv(level, **pointers),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
    except Exception as exc:  # noqa: BLE001 - the mailbox post already stood
        return f"not started: {type(exc).__name__}"
    return "started"


# --[ 6. command line ]---------------------------------------------------------


def parser() -> argparse.ArgumentParser:
    # allow_abbrev=False: `--t` must not become `--title`, and nothing but
    # the listed flags is accepted (D2).
    top = argparse.ArgumentParser(prog="notify.py", allow_abbrev=False)
    sub = top.add_subparsers(dest="command", required=True)
    s = sub.add_parser("send", allow_abbrev=False)
    s.add_argument("--level", required=True, choices=LEVELS)
    for flag in SEND_FLAGS:
        s.add_argument(flag, default="")
    t = sub.add_parser("test", allow_abbrev=False)
    t.add_argument("channel", choices=CHANNELS)
    sub.add_parser("status", allow_abbrev=False)
    sub.add_parser("channels", allow_abbrev=False)
    return top


def make_context(home: Path | None = None) -> Context:
    home = Path(home) if home else instance.resolve_pointer(instance.POINTER)
    data = json.loads((home / "instance.json").read_text())
    try:
        loaded = instance.load(home)
    except instance.InstanceError:
        loaded = None  # a broken roster leaves the org unknown: pointers only
    return Context(
        home, data, loaded, Path.cwd(), lambda: datetime.now(timezone.utc),
        oc_service.server_url(), print,
    )  # fmt: skip


def main(argv: list | None = None, ctx: Context | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        ctx = ctx or make_context()
        if args.command == "send":
            return send(ctx, args)
        if args.command == "test":
            return test_channel(ctx, args.channel)
        if args.command == "status":
            return status(ctx)
        return channels(ctx)
    except (NotifyError, instance.InstanceError, OSError, ValueError) as exc:
        sys.stderr.write(
            f"not sent: {exc}\n" if args.command in ("send", "test") else f"{exc}\n"
        )
        return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())
