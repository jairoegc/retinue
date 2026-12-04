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

### Requirement: The front-end drives the gated server only
The front-end's OpenCode provider SHALL point at the gated OpenCode server
as an external server. It SHALL NOT start a managed local OpenCode server.
The server password SHALL be entered by the operator in the front-end's
settings and SHALL never pass through a session, a prompt or a log.

#### Scenario: Managed local server
- **WHEN** the front-end's OpenCode provider has no server URL
- **THEN** the doctor reports red, since threads would run without the gate

#### Scenario: A thread is gated
- **WHEN** a thread started in the front-end attempts a push
- **THEN** the gate drafts it exactly as in any other session

### Requirement: Retinue opens its sessions as front-end threads
Every session retinue opens (a summon, a hand-off, a session for mail, a
report session, a dev-task session) SHALL open as a front-end thread when
the front-end is configured and healthy: in the target's own folder, never
in a front-end worktree, with the title, model and first message the
direct path would use. The registry SHALL record the thread id beside the
session id, and the opener SHALL receive the session id as today.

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
- **THEN** the compiled rules reach the session as they do on the direct
  path

### Requirement: Opening falls back to the server directly
When the front-end is not configured, not healthy, or a thread start
fails, retinue SHALL open the session directly on the OpenCode server, as
without a front-end, and SHALL log the reason. A fallback SHALL never
change what the session may do.

#### Scenario: Service down
- **WHEN** the T3 Code service is stopped and the orchestrator summons an
  agent
- **THEN** the session opens on the server, appears in the OpenCode web UI,
  and the summon result says it fell back

### Requirement: Closing a thread closes its session
Closing a retinue-opened session SHALL stop and remove its front-end
thread and close the OpenCode session, and SHALL refuse ids retinue did not
open, as today.

#### Scenario: Close from the orchestrator
- **WHEN** the operator says "close it" for a summoned thread
- **THEN** the thread is gone from the front-end and the session from the
  server

### Requirement: Approvals typed in a thread count
The operator's own `approve <id>` typed in a front-end thread SHALL release
the matching draft exactly as when typed in the OpenCode UI. A front-end's
own permission answers (allow once, for the session, for the workspace)
SHALL never release a gate draft.

#### Scenario: Approve from the phone
- **WHEN** the operator types `approve <id>` in a thread on the phone and
  the agent retries the identical call
- **THEN** the call runs once

#### Scenario: Workspace allow
- **WHEN** the operator picks "Allow for workspace" on a front-end card for
  a shell call that the gate drafts
- **THEN** the gate still blocks it until `approve <id>`
