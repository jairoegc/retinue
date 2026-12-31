## REMOVED Requirements

### Requirement: The front-end drives the gated server only
**Reason**: Retinue no longer runs a server for the front-end to connect to.
**Migration**: T3 starts OpenCode through retinue's wrapper, which loads the gate.

### Requirement: Opening falls back to the server directly
**Reason**: There is no second server to fall back to.
**Migration**: A failed opening is reported and retried by the next delivery.

### Requirement: Mail turns show in threads opened by hand
**Reason**: It allowed a turn sent straight to the server when no thread matched.
**Migration**: Every mail turn goes through a thread.

## ADDED Requirements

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

## MODIFIED Requirements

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
