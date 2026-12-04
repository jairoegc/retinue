# task-requests Specification

## Purpose
Work one agent asks another to do, tracked as a task in the mailbox store: created once per request, moved through its lifecycle by its owner or requester, and tied to the runs and cost it caused.

## Requirements

### Requirement: A task request creates a task in the mailbox store
A message of kind `task-request` SHALL be stored like any message and SHALL
create a task with its thread, requester (the sender), owner (the
recipient), optional tracker reference, state `requested`, timestamps and
optional deadline. Requesting work SHALL NOT authorise it: the owner's
grants and the gate decide what the work may do.

#### Scenario: A request is posted
- **WHEN** planner@acme posts a task request to dev@acme
- **THEN** a task in state `requested` exists with that thread, requester
  and owner, and the reply names it as `task-N`

### Requirement: The same request twice is one task
A task request whose requester, owner and text match an open task SHALL
return that task instead of creating another.

#### Scenario: Replayed delivery
- **WHEN** the same task request is posted twice while the first is open
- **THEN** both posts name the same `task-N` and the store holds one task

### Requirement: Each transition has one rightful actor
`accept` and `reject` SHALL be the owner's, from `requested`. `progress`
SHALL be the owner's, from `accepted` or `in_progress`. `done` SHALL be the
owner's, from `in_progress`. `cancel` SHALL be the requester's, from any
open state. A headless run SHALL NOT transition a task. Any other actor or
state SHALL be refused with the reason.

#### Scenario: The wrong agent closes a task
- **WHEN** the requester calls `done` on a task it does not own
- **THEN** the call is refused naming the owner

### Requirement: A closed task stays closed, and says so
A task in `done`, `rejected` or `cancelled` SHALL NOT change state again.
Repeating the action that closed it SHALL return the same state; any other
action SHALL be refused with a message naming the closed state, so a late
worker learns the task was cancelled instead of reporting into nothing.

#### Scenario: A late reply after cancellation
- **WHEN** the requester cancels a task and the owner then calls `progress`
- **THEN** the call is refused with "task-N is cancelled", and the task
  stays cancelled

### Requirement: Tasks read as tasks
A task SHALL be shown as `task-N` everywhere the engine prints it; thread
ids stay `t-N`. The task tool and the command line SHALL accept `task-N`,
`N` and the earlier `t-N` form.

#### Scenario: A transition names both ids
- **WHEN** the owner accepts task 3 in thread 10
- **THEN** the reply reads "task-3 (thread t-10): state is now accepted"

### Requirement: Stale tasks are reported
The doctor's mailbox area SHALL warn about each task open past its
deadline and each task `requested` for more than seven days, naming the
task, its owner and its age. It SHALL never change a task.

#### Scenario: A forgotten request
- **WHEN** a task has been `requested` for eight days
- **THEN** the doctor's mailbox area is amber and names the task and owner
