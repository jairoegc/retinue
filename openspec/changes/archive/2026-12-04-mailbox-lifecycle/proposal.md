# Proposal

## Why

The mailbox delivers and wakes well, but nothing ever ends. On 2026-12-04 the
store holds about 56 open threads and 12 `requested` tasks; nearly all are
finished work, 7 to 14 days old. Four causes, from reading threads t-31, t-63
and t-66:

- A thread closes only when someone posts into it after a limit is reached.
  A thread that finishes cleanly, or just goes quiet, stays open forever, and
  the doctor lists it as "open past deadline". There is no close command.
- `answer` needs an open question or blocker, so agents label plain reports as
  `question` (m-138, m-142, m-170) or `escalation` (m-248). Each one spends a
  wake, stays unresolved, and invites a reply nobody needs. Threads t-31, t-33,
  t-62 and t-66 ran out of wakes on routine status traffic.
- Owners answer a task-request in mail and never call accept or done, so tasks
  sit `requested` (see engine issue 2026-12-02 "task requests sit unaccepted").
- Budget-exhaustion escalations fire for threads that were simply finished,
  so the orchestrator's inbox fills with noise that hides real blockers.

## What Changes

- Add a `report` message kind: information with no reply expected. It needs no
  open question, is stored and counted as unread, starts no turn and spends no
  wake. `question`, `blocker` and `escalation` keep waking.
- Threads close on their own, silently: when a limit is reached with nothing
  left unresolved, and when a thread is *settled* (no unresolved question or
  blocker, and quiet for 6 hours). The orchestrator is told only when a thread
  closes with something still unresolved.
- Add operator commands `mailbox.py close <thread> --reason <text>` and
  `mailbox.py sweep [--dry-run]`. `sweep` applies the closing rules and the
  task expiry below to everything at once, and is the one-time discard of the
  current backlog.
- A task's owner posting in the task's thread moves `requested` to
  `in_progress` (unless the post is a rejection), and a task idle for 14 days
  in `requested`, `accepted` or `in_progress` is cancelled by the sweep with
  the reason `expired`.
- The delivery tick runs the sweep, so the backlog cannot rebuild.
- The doctor stops warning about threads that the sweep would close and warns
  only about threads open with something unresolved.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `agent-messaging`: a `report` kind; settled threads close silently; an
  exhausted thread escalates only when something is unresolved; operator
  `close` and `sweep`; the sweep runs on the delivery tick.
- `task-requests`: the owner's post moves a task to `in_progress`; idle tasks
  expire; the doctor's stale-task warning counts only what the sweep leaves.

## Impact

- `bin/mailbox.py` (store, CLI), the server delivery tick, `bin/doctor.py`
  mailbox area, the `post`/`message` tool schemas (new kind), agent guidance
  that lists message kinds.
- Instance `mailbox` key gains `settled_hours` (default 6) and
  `task_idle_days` (default 14); an org may only lower them.
- Mailbox store schema: a `closed_reason` value for sweeps; no migration of
  existing rows beyond the sweep itself.
- Gate: `sweep` and `close` stay operator commands; agents cannot run them
  (the mailbox guard already blocks direct store access).
