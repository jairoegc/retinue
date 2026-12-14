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
Health keeps checking that the server answers and restarts it; it records the
session wearing the orchestrator label if there is one, and never makes one.

Task 1.1 could not be settled on a throwaway server: a fresh server never set
the plugins up at all, not even a marker plugin listed first, so no probe
could show a tick with no session. What it did show is that `ensure`'s own
create-then-move does not set a folder up, and that on the live server the
tick runs while a session's folder is loaded — the plugin is set up per
folder, on the work of a session in it.

So mail delivery starts with the first session the operator opens after a
restart, and stops at the restart. That window costs nothing: mail is only
ever posted by an agent, an agent only runs inside a session, and a session
only runs once a folder is set up. A waiting approval (D7) is the only thing
that could want a tick in an otherwise idle server, and its own notification
can wait for the next session: the draft stays in the gate's pending folder.

### D5. Thread links
The front-end's web route is `<address>/<environment id>/<thread id>`. The
instance's `notify.front_end` holds `address` and `environment`, both
operator-owned. The notifier builds the link from the session id through
`front_end.thread_of`. It accepts links under that address or the OpenCode
server's, and still drops the rest. With no known thread, the link is the
address alone. The CLI's thread id is `<provider>:<uuid>` (`mcp:<uuid>`); the
web route shows the bare uuid, so the prefix is dropped before the id is
URL-encoded.

Checked 2026-12-14 (task 1.3, 6.3): on the phone the link opens in the
browser, on the right thread, never in the native app. A phone hands a link to
an app only for a domain the app has registered, which a tailnet address is
not. A native deep link is a separate change (`native-app-deep-link`).

A waiting approval's notice carries the link too: the pending record holds
the folder, not the session, so the mailbox store's newest session in that
folder is used (without one, the address alone).

A dev task's closing notification runs inside the session, which does not know
its own id. The notifier finds it in the dev-task registry by task id.

### D6. Matching threads opened by hand — dropped
Task 1.2 listed the front-end's threads: each carries `projectId`, never a
folder, and `t3 project list --json` does not exist to map the id to one. Only
one thread exists in this front-end, and it is the one retinue already
recorded when it opened it. A session cannot be matched to a thread it did not
open, so group 4 is dropped. A mail turn goes to the session directly, as it
does today, and a notification for a thread retinue did not open links to the
front-end rather than to the thread (D5).
