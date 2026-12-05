import mailbox
import sqlite3
import time

import oc_service

from .core import AMBER, GREEN, RED, Context, Result, read_json, state_root

IDLE_SECONDS = 86400


def check_mailbox(ctx: Context) -> list:
    # Same folder as the health record: tests point both at a temp dir.
    path = ctx.state_dir / mailbox.MAILBOX_FILE.name
    if not path.exists():
        return [Result("mailbox", GREEN, "no agent mail yet")]
    actors = mailbox.Actors(
        ctx.loaded.roster,
        ctx.loaded.orchestrator["id"],
        repo_root=ctx.loaded.repo_root(),
        orgs=tuple(ctx.loaded.data.get("orgs", {})),
    )
    try:
        store = mailbox.Store(path, actors)
        try:
            stale = store.stale()
            open_threads = len(store.threads(open_only=True))
        finally:
            store.close()
    except (OSError, sqlite3.Error) as exc:
        return [Result(
            "mailbox", RED, f"{path.name} unreadable: {exc}",
            fix=f"move {path} aside; the mailbox starts a new one",
        )]  # fmt: skip
    results = []
    if stale.get("stale_tasks"):
        # Reported only: a task changes on its owner's or requester's word.
        lines = "; ".join(
            f"{mailbox.task_label(t['task'])} for {t['owner']} "
            f"({t['reason']}, {t['state']}, {t['age_days']} days)"
            for t in stale["stale_tasks"]
        )
        results.append(Result(
            "mailbox", AMBER, f"stale tasks: {lines}",
            fix="ask the owner to accept, reject or finish it, or the requester to cancel it",
        ))  # fmt: skip
    if stale["overdue_threads"]:
        ids = ", ".join(f"t-{t}" for t in stale["overdue_threads"])
        results.append(Result(
            "mailbox", AMBER, f"open past their deadline with a question or blocker unresolved: {ids}",
            fix="python3 bin/mailbox.py show <id>, then answer, resolve or `close <id> --reason ...`",
        ))  # fmt: skip
    if stale["undelivered"]:
        ids = ", ".join(f"m-{m}" for m in stale["undelivered"])
        results.append(Result(
            "mailbox", AMBER, f"undelivered for over a day: {ids}",
            fix="open a session for the recipient, or resolve the message",
        ))  # fmt: skip
    if stale["refused_opens"]:
        lines = "; ".join(
            f"m-{r['message']} for {r['agent']}: {r['reason']}"
            for r in stale["refused_opens"]
        )
        results.append(Result(
            "mailbox", AMBER, f"sessions not opened for mail in the last day: {lines}",
            fix="read the reason; the message waits until a session of the agent opens",
        ))  # fmt: skip
    results.extend(_idle_mail_sessions(ctx))
    return results or [Result("mailbox", GREEN, f"readable, {open_threads} open")]


def _server_sessions(ctx: Context) -> list:
    if ctx.server_sessions is not None:
        return ctx.server_sessions()
    client = oc_service.server_client()
    if client is None:
        raise RuntimeError("no server installed")
    return client.list_sessions()


def _idle_mail_sessions(ctx: Context) -> list:
    """Sessions mail opened that have sat idle for over a day.

    Only the operator closes a session, so this only lists them.
    """
    registry = read_json(state_root(ctx) / "spawned.json", {})
    now = time.time()
    old = {
        sid: entry
        for sid, entry in registry.items()
        if isinstance(entry, dict)
        and entry.get("mail_thread") is not None
        and now - float(entry.get("opened_at") or now) > IDLE_SECONDS
    }
    if not old:
        return []
    try:
        listed = {str(s.get("id")): s for s in _server_sessions(ctx)}
    except (OSError, RuntimeError, ValueError) as exc:  # only means "unknown"
        return [Result(
            "mailbox", AMBER,
            f"{len(old)} session(s) opened by mail over a day ago; idle state "
            f"unknown ({exc})",
            fix="start the server, then run the doctor again",
        )]  # fmt: skip
    idle = []
    for sid, entry in sorted(old.items()):
        record = listed.get(sid)
        if record is None:
            continue
        updated = float((record.get("time") or {}).get("updated") or 0)
        if updated > 1e11:
            updated /= 1000.0
        if now - updated > IDLE_SECONDS:
            idle.append(f"{entry.get('name', sid)} ({sid})")
    if not idle:
        return []
    return [Result(
        "mailbox", AMBER, f"opened by mail and idle over a day: {', '.join(idle)}",
        fix="close them on the operator's word: python3 bin/spawn.py close <id>",
    )]  # fmt: skip
