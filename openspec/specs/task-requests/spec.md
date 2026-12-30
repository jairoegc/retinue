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

### Requirement: Tasks are listed with their threads
The thread list SHALL name each thread's tasks with their state and owner.

#### Scenario: The operator looks for pending work
- **WHEN** the operator lists the threads
- **THEN** a thread with a task shows `task-N`, its state and its owner

### Requirement: Stale tasks are reported
The doctor's mailbox area SHALL warn about each task open past its
deadline and each task `requested` for more than seven days that the sweep
has not yet expired, naming the task, its owner and its age. It SHALL list
threads open with an unresolved message, and SHALL NOT list threads the
sweep would close. It SHALL never change a task or a thread.

#### Scenario: A forgotten request
- **WHEN** a task has been `requested` for eight days
- **THEN** the doctor's mailbox area is amber and names the task and owner

#### Scenario: A finished thread past its deadline
- **WHEN** a thread is past its deadline with nothing unresolved
- **THEN** the doctor does not list it

### Requirement: The owner's post on the thread starts the task
When the owner of a task in `requested` posts a message on the task's thread other than a rejection, the task SHALL move to `in_progress`. An explicit `reject` SHALL still move it to `rejected`. The move SHALL NOT authorise any work, and SHALL NOT change a task already in another state.

#### Scenario: The owner answers instead of accepting
- **WHEN** the owner of a `requested` task answers the request in its thread
- **THEN** the task is `in_progress` and its owner and requester are unchanged

#### Scenario: A requester's follow-up
- **WHEN** the requester posts again on the thread of a `requested` task
- **THEN** the task stays `requested`

### Requirement: Idle tasks expire
A task open in `requested`, `accepted` or `in_progress`, with no message on its thread and no transition for 14 days, SHALL be cancelled with the reason `expired`, by the sweep on the delivery tick or by the operator's `sweep`. The instance MAY change the period under its `mailbox` key as `task_idle_days`; an org override there MAY only lower it. An expired task SHALL stay readable, and the owner calling any action on it SHALL be refused with "task-N is cancelled (expired)".

#### Scenario: A forgotten request
- **WHEN** a task has been `requested` for 15 days with no message on its thread
- **THEN** it is `cancelled` with the reason `expired`

#### Scenario: Activity keeps it alive
- **WHEN** a task has been open for 20 days but its thread had a message 3 days ago
- **THEN** the task is not expired
