# Proposal

Tracker: EST-32. Step 5 of the option A sequence; needs EST-6 and EST-31.
The design is written when step 4 is done.

## Why

The orchestrator was the one window over the team. T3 is that window now, and
the operator talks to the agents directly: the orchestrator's share of session
activity fell from 43% in mid November to 0% in the week of 2026-12-21.

It is also the only session that must see every org, which makes it the
exception in the sandbox and in the messaging rules.

## What Changes

| What it does today | Where it goes |
|---|---|
| Choosing who does the work | the operator, in T3 |
| Delegating | any agent, inside its own org, with a tool |
| Receiving blockers and escalations | a notice to the operator that opens the thread |
| Adding and running routines | asked for in any session, on a card; the timer runs the agent directly |
| Doctor fixes | the doctor proposes; each fix that changes something raises a card |
| Seeing every org | `bin/status.py`, read-only, and the T3 panel |
| Asking the gate agent for a review | already gone with EST-31 |

- The orchestrator and the gate agent leave the roster. The folder
  `~/repo/agents/orchestrator` stays as the instance's configuration.
- Delegation becomes the tool `retinue_delegate`, because a boxed shell
  cannot start another agent's run.
- The orchestrator's sandbox exemption ends.

## Capabilities

### New Capabilities
- `team-status`: one read-only view of every org, for the operator.

### Modified Capabilities
- `agent-delegation`, `agent-messaging`, `doctor`, `engine-instance`,
  `scheduled-routines`.

## Impact

- `delegate.py`, `spawn.py`, the mailbox, `schedule.py`, `doctor.py`, the
  plugin tools, `roles/`, the cards in `bin/cards/`, the instance's
  `CLAUDE.md` and `roster.json`.
- About 55 engine files mention the orchestrator, many as the owner of a state
  file. That owner becomes the engine.
- `est-12-product-boundaries` describes the products after this change.

## OpenCode 2.6.7 (measured in EST-29)

OpenCode now ships `session.create` and `session.prompt`, on by default. They
skip the mailbox, its budgets and org limits, and today only the gate's
unknown-call card stops them. Decide here whether to deny them.
`opencode run` waits for a background subagent, so a delegation that uses one
still returns its full answer.
