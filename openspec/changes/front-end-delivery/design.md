# Design

## Context

- `_wake_target` in `bin/mailbox.py` picks the agent's most recently active
  `accept` session. It ignores which session the mail thread belongs to.
- `oc_service.py` creates an orchestrator session at server start
  (`ensure`, from `ExecStartPost`) and again on any health tick that finds
  none, so closing it never lasts.
- The front-end shows only turns it sent. `front_end.py` records the thread
  id of sessions retinue opened. A thread opened by hand has no record, so a
  mail turn in it runs unseen.
- The front-end's CLI does not report the OpenCode session id of a thread.
- `notify.py` drops any link that is not under the OpenCode server's URL.
- The gate writes a pending record for each draft (folder, tool, kind of
  target, time) and removes it on approval, but not on a decline.

## Goals / Non-Goals

**Goals:** mail never interrupts an unrelated thread; every turn is visible
where possible; a notification opens the right thread; a waiting approval
reaches the operator.

**Non-Goals:** task-wide approvals; a status board; pets; the front-end
vendor's own push service, which the managed policy turns off; changing the
`hold` and `refuse` modes.

## Decisions

### D1. A message wakes a session of its own thread
A session takes part in a mail thread when it posted in it, was spawned for it,
or was opened or woken for it. The `messages` and `deliveries` tables already
hold all of this, so no schema change is needed. For each message:

1. The most recently active live `accept` session taking part gets the turn.
2. If the only live sessions taking part are in `hold`, they show the count
   and no turn starts.
3. Otherwise the agent's live mail session gets it. A mail session is one
   opened for mail (a `deliveries` row of kind `open`).
4. With no live mail session, one is opened, unless all the agent's live
   sessions are in `hold`.

Opening a session per mail thread was rejected: a burst of unrelated messages
would open one session each.

### D2. The unread count stays in every session
Limiting it to the thread's own sessions would hide mail from an operator who
keeps every session in `hold`. The cost is that an agent may still choose to
read unrelated mail.

### D3. One escalation per tick
A tick that closes several threads with unresolved messages posts one
escalation listing them, with one notification. Closures caused by a post are
single and stay as they are. `about` is set only when one thread is listed.

### D4. No guaranteed orchestrator session
`ensure`, its `ExecStartPost` line and the creation in `health` are removed.
Health keeps checking that the server answers and restarts it. Mail, briefs
and reports already open their own sessions. Before removal, task 1.1 proves
the delivery tick runs after a restart with no session open. If it does not,
the health tick makes one read-only request for the orchestrator's folder, so
the server loads the plugin without creating a session.

### D5. Thread links
The front-end's web route is `<address>/<environment id>/<thread id>`. The
instance's `notify.front_end` holds `address` and `environment`, both
operator-owned. The notifier builds the link from the session id through
`front_end.thread_of`. It accepts links under that address or the OpenCode
server's, and still drops the rest. With no known thread, the link is the
address alone. Thread ids are URL-encoded, since they can contain a colon.

A dev task's closing notification runs inside the session, which does not know
its own id. The notifier finds it in the dev-task registry by task id.

### D6. Matching threads opened by hand
`front_end.py` lists the front-end's threads and matches a session by folder,
model and creation time. Only a single match is recorded. With none or
several, a mail turn goes directly to the session as today, and the doctor
counts it. Task 1.2 tests this first. If it is unreliable, group 4 is dropped
and the direct path stays.

### D7. Waiting approvals
The delivery tick reads the gate's pending records. One older than two minutes
and with no outcome in the card log since it was written is sent once, at
`action` level, with the target kind and the agent, never the command. Two
minutes keeps approvals answered at the desk off the phone. The notifier's
hourly limit still applies.

## Risks / Trade-offs

- [An agent ends its turn waiting for an answer and its session goes stale] →
  the answer goes to the mail session, where the operator can see it.
- [The thread match picks the wrong thread] → only a single match counts.
- [The front-end changes its route] → its version is pinned; the doctor's
  version check covers an upgrade.
- [`self-notify` also modifies "Agents can escalate to the orchestrator"] → the
  delta here carries that change's notification text, so `self-notify`'s
  `agent-messaging` delta is superseded and must not be applied after it.

## Migration Plan

1. Ship the engine change, then rerun `oc_service.py install` so the unit loses
   its `ExecStartPost` line.
2. The operator closes the leftover orchestrator session once.
3. The operator adds `notify.front_end` to the instance.

Rollback: reinstall the previous engine version and its unit.

## Open Questions

None. Tasks 1.1 and 1.2 each have a fallback above.
