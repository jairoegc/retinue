# Design

## Context

See proposal.md for the problem. Current state, from `bin/mailbox.py`:
`Store._exhausted` is evaluated only inside a post, and `Store._close` both
sets `closed_at` and posts the escalation. So a thread is closed only by a
post that finds a limit reached, and every close escalates. The CLI has
`post`, `threads`, `show`, `task` and `api`. The `answer` kind requires an
open question or blocker (`answers`). The doctor's `stale()` lists threads
with `closed_at IS NULL AND deadline < now`. A direct read of the store is
blocked by the gate, so the sweep must be an engine command.

## Goals / Non-Goals

**Goals:**
- Finished work leaves the open list without anyone posting again.
- The orchestrator is told about a thread only when something was left
  unresolved.
- Status traffic costs no wake.
- One-time clean-up of the current backlog, reversible by reading
  (messages are never deleted).

**Non-Goals:**
- No deletion of messages or threads; closing is a flag.
- No change to delivery modes, the approve rule, budgets other than the
  two new keys, or provider routing.
- No change to who can create a task or what a task authorises.
- Not fixing the planner's wrong "MCP unavailable" blocker (t-66 m-256); that
  is agent guidance in an org, not the mailbox.

## Decisions

1. **A single `settle()` function, called from three places.** The post
   path, the delivery tick and `sweep` all call one function that decides
   `deadline`, `limit` and `settled` closes. Alternative: a separate cron or
   systemd timer. Rejected: the server already has a tick, and a second
   scheduler is one more thing to break.
2. **`_close` takes `escalate: bool`, set by "something unresolved".**
   "Unresolved" = a `question` or `blocker` with no
   `resolved_at`. An `escalation` is never outstanding: nobody can resolve
   one (`resolve` accepts only question and blocker) and it already reached
   the orchestrator and the operator when it was posted. Alternative: never escalate on a limit. Rejected: a thread
   that ran out of budget with an open blocker is exactly what the
   orchestrator must hear about.
3. **`report` is a kind, not a flag on `answer`.** A flag on `answer` keeps
   the "needs a question" rule and the wake. A distinct kind keeps the
   wake rule in one place: kinds `question`, `blocker`, `escalation`,
   `answer` wake; `report` does not. Alternative: let `answer` post without
   `answers`. Rejected: it would make "answered" ambiguous for the audit
   view.
4. **A report counts as unresolved never, and as activity always.** It
   postpones `settled` (the six-hour clock starts at the last message) but
   never blocks it.
5. **Six hours and 14 days are defaults, not constants.** Both come from the
   instance's `mailbox` key and an org may only lower them, as with the
   existing limits. Six hours is long enough for an agent's second turn
   after a human delay, short enough that the open list is the work in
   progress. Fourteen days matches the doctor's existing seven-day warning
   doubled.
6. **Owner's post starts the task.** Done where the post is stored, by
   checking the task row for the thread, so no agent has to call `accept`.
   It moves only `requested` to `in_progress`; `accepted` is skipped on
   purpose (the owner did the work, there is nothing to accept). The explicit
   `accept`, `reject`, `progress` and `done` calls keep working.
7. **`close` and `sweep` are CLI-only and refused to agents.** The operator
   runs them through the orchestrator; delegated runs and sessions are
   blocked by the existing mailbox guard (no store access) and by a check on
   the calling environment, the same one `post` uses.
8. **`sweep --dry-run` first.** The one-time discard is a dry run, a look at
   the list, then the real sweep, so a thread with a live blocker is not
   closed by surprise. Threads with something unresolved are not closed by
   `sweep` unless past their deadline; those are listed in one report.

## Risks / Trade-offs

- [A settled thread closes just before someone wants to continue it] → the
  recipient opens a new thread; the closed one stays readable and the
  refusal message names the closed thread.
- [An agent labels a real question as `report`] → it won't wake the
  recipient. Mitigation: the tool description states "a report expects no
  reply"; agent guidance lists the kinds; the audit view shows the kind.
- [Auto-cancelling a task hides work an owner still does] → the task
  expires only after 14 days with no message and no transition; any
  message on its thread resets the clock.
- [The sweep closes a thread that matters] → messages are kept; `sweep`
  prints each closed thread and its reason; `--dry-run` first.

## Migration Plan

1. Land the code and tests on `dev`.
2. Run `sweep --dry-run`, review the list with the operator, run `sweep`.
3. Promote `dev` → `stage` → `prod` and push.
4. Add `report` to the agent guidance that lists the message kinds, and say
   there when to use it; no agent repo needs a change otherwise.
5. Rollback: revert the engine commit. Closed threads stay closed; reopening
   is not offered, and a new thread is the way on.
