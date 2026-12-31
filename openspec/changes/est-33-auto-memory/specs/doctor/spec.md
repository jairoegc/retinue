## REMOVED Requirements

### Requirement: The passive check covers learning
**Reason**: `learn`, `LEARNED.md` and its branches are removed.
**Migration**: See "The passive check covers memory".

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
  - **logs:** no run row names a non-roster agent without its org's persona
    titles
  - **mailbox:** the mailbox is readable, no thread is past its deadline, and
    no message has waited undelivered for a day
  - **memory:** as "The passive check covers memory" states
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

## ADDED Requirements

### Requirement: The passive check covers memory
The `memory` area SHALL be red when a store cannot be written or its cloud
features are on. It SHALL be amber when capture has not run for two days or
the local model has not answered for a week. It SHALL show how many notes are
candidates, confirmed and archived per agent.

#### Scenario: Capture stopped
- **WHEN** the capture timer last ran three days ago
- **THEN** the area is amber and names the unit
