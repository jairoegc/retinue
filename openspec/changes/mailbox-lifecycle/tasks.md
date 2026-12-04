# Tasks

## 1. Closing rules

- [x] 1.1 Add `settle()` in the mailbox store: close on deadline, limit or settled (6 h quiet, nothing unresolved), with `escalate` only when something is unresolved; verify with a store test for each reason and for "question open stays open".
- [x] 1.2 Read `settled_hours` and `task_idle_days` from the instance `mailbox` key, an org override only lowering them; verify with the existing limits tests extended.
- [x] 1.3 Call `settle()` from the post path and the delivery tick; verify a thread past its deadline closes within one tick with no post.

## 2. The `report` kind

- [x] 2.1 Accept `report` in the store, the `post` CLI choices, the headless kinds and the session tool schema; verify a report posts with no question open.
- [x] 2.2 Make a report start no turn, open no session and spend no wake in every delivery mode; verify with delivery tests for `accept`, `hold` and no live session.
- [x] 2.3 Document the kinds and when to use `report` in the agent guidance that lists message kinds, and verify the doc check passes.

## 3. Operator commands

- [x] 3.1 Add `mailbox.py close <thread> --reason` and `sweep [--dry-run]`, refused to agent sessions and headless runs; verify with tests for the operator path, `--dry-run` changing nothing, and the refusals.
- [x] 3.2 `sweep` prints each closed thread, its reason and the unresolved ones in one report; verify the output against a fixture store.

## 4. Task lifecycle

- [x] 4.1 Move a task from `requested` to `in_progress` on the owner's post on its thread, unless it is a rejection; verify the owner's answer, a requester follow-up (no move) and an explicit `reject`.
- [x] 4.2 Expire tasks idle for `task_idle_days` with the reason `expired`, refusing later actions with "task-N is cancelled (expired)"; verify with a clock-moved test, including a thread message resetting the clock.
- [x] 4.3 Update the doctor's mailbox area: warn only on tasks the sweep leaves and threads with something unresolved; verify the doctor test and `bin/doctor.py --area mailbox`.

## 5. Apply and release

- [x] 5.1 Run `make test` (and `PATH=$HOME/.bun/bin:$PATH make test-plugin`) on `dev`; verify green.
- [x] 5.2 Run `sweep --dry-run`, show the operator the list, then run `sweep` for the backlog; verify `bin/doctor.py --area mailbox` is green and `mailbox.py threads --open` lists only live work.
- [x] 5.3 Promote `dev` → `stage` → `prod` with local no-ff merges and push; verify `git merge-base --is-ancestor <commit> origin/prod`.

## Workflow follow-up

- Archive the change with `/opsx:archive` once 5.3 is done.
- Close the engine issue `engine-issues/2026-12-02-task-requests-sit-unaccepted.md` as fixed by this change.
