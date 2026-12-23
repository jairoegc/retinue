# Proposal

Tracker: EST-34. Step 7 of the option A sequence; needs EST-32. It carries out
the verdicts of the feature review of 2026-12-14.

## Why

Some parts have no use, but still cost code, tests, gate rules and doctor
checks. Numbers from `docs/feature-review.md` in the instance.

## What Changes

| Part | Use seen | Verdict |
|---|---|---|
| Swarm | never delegated to | remove the agent, its binding and its budget line |
| Scheduled checks ("tell me when X") | none exists | remove; a routine with an expiry covers it |
| Morning brief | its run folder exists; no timer seen on 2026-12-14 | remove; the operator confirmed on 2026-12-23 that it is not used |
| Knowledge proposals | 0 ever made | remove proposals; search and read stay |
| Spend | collected every 5 minutes, never seen | keep the data, which the budgets read; collect hourly; one monthly notice |
| Agents with no use | see the review | the operator picks which leave the roster |

Scheduled routines, the gate and the sandbox stay.

## Capabilities

### Modified Capabilities
- `scheduled-checks`: removed.
- `scheduled-routines`: a routine can end when its condition is met.
- `knowledge-contract`: read-only.
- `run-logs`: a monthly spend notice.

## Impact

- `brief.py`, `schedule.py`, `knowledge.py`, `session_spend.py`, `scout.py`
  and `pet_looks.py` where they name swarm, the doctor, the cards in
  `bin/cards/`, `instance.example`.
- Dev tasks on Copilot do not use swarm and stay.
- A repo that leaves the roster can still be mailed and opened as the implicit
  agent of its folder.

## OpenCode 2.6.7 (measured in EST-29)

Built-in automations stay off (EST-29) and do not replace scheduled routines:
a shell automation is approved once and then runs outside the gate.
