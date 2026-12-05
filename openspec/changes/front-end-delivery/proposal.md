# Proposal

## Why

The operator now works in front-end threads, one per task or topic, with
several threads per agent. Delivery still assumes one main session per agent:
mail lands in whichever thread was used last, and the server keeps recreating
an orchestrator session nobody opens. Notifications cannot link to a thread,
and nothing notifies the operator when an approval is left waiting.

## What Changes

- Agent mail starts a turn only in a session that takes part in that mail
  thread. Other mail goes to one separate mail session per agent.
- Threads that close together with unresolved messages produce one escalation
  instead of one each.
- **BREAKING**: the server and its health check no longer create an
  orchestrator session. `oc_service.py ensure` is removed.
- Notifications link to the front-end thread they are about, or to the
  front-end itself when the thread is unknown.
- An approval left unanswered for two minutes notifies the operator.
- Threads the operator opened by hand are matched to their sessions, so mail
  turns show in them.

Not in this change: task-wide approvals, a status board, and pets.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `agent-messaging`: which session a message wakes, the separate mail session,
  and one escalation for threads that close together.
- `agent-runs`: the guaranteed orchestrator session is removed.
- `doctor`: a missing orchestrator session is no longer a finding.
- `front-end`: thread links in notifications, matching of hand-opened threads,
  and notifications for waiting approvals.

## Impact

- Engine: `bin/mailbox.py`, `bin/oc_service.py`, `bin/front_end.py`,
  `bin/notify.py`, `bin/devtask.py`, `bin/doctor_checks/opencode.py`,
  `opencode/mailbox.ts` and their tests.
- Instance: the `notify` key gains the front-end's address and environment id.
  The server unit must be reinstalled.
- Builds on the notifier from `self-notify`. Notifications need at least one
  channel configured there. The mail and session changes do not.
