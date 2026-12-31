# front-end Specification

## Purpose
T3 Code as the operator's window over retinue: every session retinue opens
appears in it as a thread, on the same gated OpenCode server, with a
direct fallback when T3 Code is unavailable.

## Requirements

### Requirement: The front-end runs as a pinned, policy-capped service
When the instance names T3 Code as its front-end, T3 Code SHALL run as a
user service from a pinned CLI version, bound to the tailnet address, with
a managed policy that turns off telemetry, T3 Connect, webhooks, cookie
import, the preview tunnel and self-update, allows only the local and
remote clients and only the OpenCode driver. It SHALL NOT be exposed to the
internet.

#### Scenario: After a restart
- **WHEN** WSL restarts and the user manager starts
- **THEN** the T3 Code service is active without anyone opening a terminal

#### Scenario: Telemetry
- **WHEN** the service has run for a day
- **THEN** it has opened no connection to a T3 Code telemetry or Connect
  host

#### Scenario: Version drift
- **WHEN** the installed `t3` version differs from the pinned one
- **THEN** the doctor reports it amber and nothing updates it on its own

### Requirement: Retinue opens its sessions as front-end threads
Every session retinue opens (a summon, a hand-off, a session for mail, a report
session, a dev-task session) SHALL open as a front-end thread: in the target's
own folder, never in a front-end worktree, with the given title, model and
first message. The registry SHALL record the thread id beside the session id,
and the opener SHALL receive the session id.

#### Scenario: Summon appears on the phone
- **WHEN** the orchestrator summons `planner@acme` with a task
- **THEN** a thread `planner@acme: <title>` appears in the front-end on
  the desktop and the phone, in the planner's repo, and the reply thread
  works as before

#### Scenario: Mail wakes an agent with no live session
- **WHEN** a message reaches an agent with no live session
- **THEN** the session opened for it is a front-end thread

#### Scenario: Folder rules
- **WHEN** the target folder has a `CLAUDE.md` and no `AGENTS.md`
- **THEN** the compiled rules reach the session with its first message

### Requirement: Closing a thread closes its session
Closing a retinue-opened session SHALL remove it from the engine's registry and
its thread map, so no later turn is sent to it, and SHALL refuse ids retinue
did not open. The thread itself stays in the front-end, whose CLI cannot delete
it, and the answer SHALL say so.

#### Scenario: Close from the orchestrator
- **WHEN** the operator says "close it" for a summoned thread
- **THEN** the engine forgets the session and names the thread to remove by hand

### Requirement: Approvals typed in a thread count
The operator's own `approve <id>` typed in a front-end thread SHALL release the
matching draft. A front-end's own permission answers (allow once, for the
session, for the workspace) SHALL never release a gate draft.

#### Scenario: Approve from the phone
- **WHEN** the operator types `approve <id>` in a thread on the phone and
  the agent retries the identical call
- **THEN** the call runs once

#### Scenario: Workspace allow
- **WHEN** the operator picks "Allow for workspace" on a front-end card for
  a shell call that the gate drafts
- **THEN** the gate still blocks it until `approve <id>`

### Requirement: A notification opens its thread
When the instance names the front-end's address, a notification about a session
SHALL link to that session's front-end thread. When the thread is unknown, it
SHALL link to the front-end's address. The address SHALL come only from
operator-owned settings, and a link to any other host SHALL be dropped.

#### Scenario: A dev task finishes
- **WHEN** a dev task opened as a front-end thread notifies that it is done
- **THEN** the notification's link opens that thread

#### Scenario: Unknown thread
- **WHEN** a notification is about a session with no known thread
- **THEN** its link opens the front-end

#### Scenario: A link elsewhere
- **WHEN** a caller passes a link to another host
- **THEN** the notification is sent without it

### Requirement: A waiting approval reaches the operator
An approval left unanswered for two minutes SHALL notify the operator once, at
`action` level, naming the agent and the kind of action. The notification SHALL
NOT carry the command or its content, and SHALL NOT be able to approve it.

#### Scenario: The operator is away
- **WHEN** an agent's push waits two minutes for approval
- **THEN** the operator gets one notification saying a push is waiting

#### Scenario: Answered at the desk
- **WHEN** an approval is granted or declined within two minutes
- **THEN** no notification is sent

### Requirement: T3 manages the only OpenCode server, through the wrapper
The front-end's OpenCode provider SHALL start OpenCode through retinue's
wrapper, and no other OpenCode server SHALL run for retinue. The wrapper SHALL
start the pinned version with the instance's plugins, account environment and
outer box, and SHALL refuse to start when any of them is missing.

#### Scenario: A thread is gated
- **WHEN** a thread started in the front-end attempts a push
- **THEN** the gate asks for approval as in any other session

#### Scenario: The binary was updated from the front-end
- **WHEN** the installed OpenCode is not the pinned version
- **THEN** the wrapper refuses to start and names both versions

#### Scenario: Two accounts
- **WHEN** a personal repo and a company repo each run a Claude turn
- **THEN** each uses its own org's login, in the same OpenCode process

### Requirement: An opening that fails is reported
When the front-end is down or a thread cannot start, no session SHALL be
opened elsewhere. The caller SHALL get the reason. When a message was waiting,
it SHALL stay unread until a later tick delivers it.

#### Scenario: T3 is stopped
- **WHEN** a message reaches an agent with no live session while T3 is stopped
- **THEN** the message stays unread and is delivered after T3 returns

### Requirement: Mail turns go through a thread
A mail turn SHALL be sent through the front-end thread of the recipient's
session. When a session has no known thread, the message SHALL go to the
recipient's mail session, opened if needed.

#### Scenario: Session with no known thread
- **WHEN** an answer arrives for a session whose thread is unknown
- **THEN** the turn runs in the recipient's mail thread
