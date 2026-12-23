# Proposal

Tracker: EST-35. Step 8, the last of the option A sequence; needs EST-31 and
EST-32.

## Why

Now and then an agent of one org needs to ask something to an agent of
another. Today only the orchestrator can cross orgs, and EST-32 retires it.
The operator wants this to stay possible, as rare as it can be, and without
internal information passing.

## What Changes

- Closed by default. An agent may write one question to an agent of another
  org.
- The operator reads the full text and both orgs on a card before it is
  delivered. The answer goes through a second card.
- Text only: no files, paths, memory, delegation or access to sessions.
- One approval per message. There is no standing permission.

## Limit

The card shows exactly what leaves. Whether it is internal information is the
operator's judgement; code only refuses what the secrets guard recognises.

## Capabilities

### Modified Capabilities
- `agent-messaging`: the cross-org exception, on two cards.

## Impact

- The mailbox's address check and the message tool.
- `retinue-gate`: the message tool raises a card when the recipient is in
  another org.

## OpenCode 2.6.7 (measured in EST-29)

OpenCode's own `session.prompt` can message a session in another folder. The
closed-by-default rule must cover it, not only the mailbox.
