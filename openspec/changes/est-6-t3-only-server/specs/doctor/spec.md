## REMOVED Requirements

### Requirement: The doctor checks the front-end
**Reason**: There is no fallback to count and no server for the provider to point at.
**Migration**: The `front-end` area is red whenever no session could open.

### Requirement: The OpenCode area reports the binary the engine resolves
**Reason**: There is no server unit to compare the binary with.
**Migration**: The area names the resolved binary; the wrapper check covers the version.

### Requirement: The passive check covers the OpenCode server
**Reason**: The server unit, its health task and its password are gone.
**Migration**: The `opencode` area checks what T3 starts.

## ADDED Requirements

### Requirement: The doctor reports the front-end every session needs
The doctor SHALL report a `front-end` area: the CLI is installed; a version is
pinned; the installed managed policy matches the instance's; and the service
answers. It SHALL be red when any of these fails, or when the instance names no
front-end, since no session can open. It SHALL NOT run the front-end's CLI.

#### Scenario: Healthy
- **WHEN** every check passes
- **THEN** the area is green

#### Scenario: Service stopped
- **WHEN** nothing answers on the service's port
- **THEN** the area is red and names installing the service

#### Scenario: No front-end named
- **WHEN** the instance has no `front_end`
- **THEN** the area is red, saying no session can open

### Requirement: The OpenCode area names the binary the engine resolves
The area SHALL report the OpenCode binary the engine resolves (the instance's
`opencode.bin`, else PATH): green naming the path when it resolves, red when
nothing resolves or the configured path is missing.

#### Scenario: Binary resolved
- **WHEN** the engine resolves the OpenCode binary
- **THEN** the area has a green line naming the resolved path

#### Scenario: No binary
- **WHEN** `opencode.bin` is unset and `opencode` is not on PATH
- **THEN** the area is red and names setting `opencode.bin` in `instance.json`

### Requirement: The passive check covers the OpenCode that T3 starts
The `opencode` area SHALL be red when the wrapper would refuse to start. It
SHALL be amber when an old server unit is still installed or when mail delivery
has not run in the last ten minutes. A stopped OpenCode SHALL NOT be a fault.
The check SHALL NOT read any login or password. Which binary the front-end's
provider names is not checked, since the front-end's data is not read.

#### Scenario: OpenCode stopped by T3
- **WHEN** no session has run for an hour and no OpenCode process exists
- **THEN** the area is green

#### Scenario: Wrong version
- **WHEN** the installed OpenCode is not the pinned version
- **THEN** the area is red and names both versions

#### Scenario: Delivery stopped
- **WHEN** the delivery timer has not run for ten minutes
- **THEN** the area is amber and names the unit

## MODIFIED Requirements

### Requirement: The passive check covers every area for free
`doctor.py` SHALL check every area named in the scenario below without
spending any model usage and without changing anything, and SHALL report one
traffic light per area.

#### Scenario: Areas checked
- **WHEN** the passive check runs
- **THEN** it checks each area as its bullet states:
  - **instance:** the pointer resolves, the instance loads, every
    prompt it names exists, and the instance's `bin` link and every gated
    repo's hook files resolve
  - **instructions:** the external-import approval is set for the instance
    project
  - **gate:** every delegable agent has the engine's gate plugin directory,
    and every recruited developer's repo has the gate's hooks for Copilot
    dev tasks
  - **harness:** no roster agent names `harness: claude`
  - **phone:** the instance names a front-end, no Claude Remote Control
    unit is enabled, and lingering is enabled
  - **schedule:** timers and `schedule.json` agree in both directions
  - **dev tasks:** every open dev task's worktree exists and its session is
    known
  - **agents:** no agent has three or more consecutive failed delegations,
    and no scheduled check has three or more consecutive UNREADABLE
    outcomes
  - **environment:** no provider variable is set in the systemd user
    environment
  - **accounts:** each Claude config directory the login wrapper can choose
    is logged in, and no two agents share an account
  - **cast:** the cast folder exists, and each persona role has its file
  - **grants:** every grant names a known agent and a path that still exists
  - **knowledge:** each organization's knowledge root exists and is readable,
    and its proposals folder is writable
  - **learn:** each agent's skill links resolve, and its learned notes are
    imported and reviewed in time
  - **logs:** no run row names a non-roster agent without its org's persona
    titles
  - **mailbox:** the mailbox is readable, no thread is past its deadline, and
    no message has waited undelivered for a day
  - **opencode:** each OpenCode agent meets the scenarios below
  - **pets:** the pulse unit is active, answers, reads OpenCode, and stays
    within its CPU budget
  - **providers:** each provider a tier names maps to an OpenCode provider,
    and no agent names a tool its harness cannot reach
  - **skills:** each agent's engine skills are linked
  - **specs:** no main spec names a persona; the role id is written instead

#### Scenario: Dead Remote Control unit
- **WHEN** a `claude-rc-*` Remote Control unit is still enabled, running or not
- **THEN** the phone area is red, naming the unit, with disabling it as the fix

#### Scenario: OpenCode agent without hooks
- **WHEN** a delegable agent runs on the OpenCode harness and its repo has no
  Claude hooks
- **THEN** the gate area is green for it, because the plugin, not the hooks,
  gates that harness

#### Scenario: Import approval missing
- **WHEN** the instance project has not approved external imports
- **THEN** the instructions area is red, with the fix "start `claude` in
  the instance repo once and approve the import"

#### Scenario: Connector silently broken
- **WHEN** an agent's last three delegations failed
- **THEN** the agents area is amber for that agent, naming the last error
  subtype

### Requirement: Only the orchestrator runs fixes, and asks unless safe
The orchestrator SHALL be the only one that runs a doctor fix. A fix
marked safe SHALL be run without asking and reported afterwards. Safe
means local, idempotent and reversible, touching no approval,
credential, company file or tracked file. Every other fix SHALL be shown
to the operator and run only after their yes.

#### Scenario: Unit restart
- **WHEN** the report's only red or amber item is a stopped pulse unit
- **THEN** the orchestrator restarts it and tells the operator what it did

#### Scenario: Connector re-authorisation
- **WHEN** a fix requires re-authorising a connector
- **THEN** the orchestrator shows the steps and does nothing itself
