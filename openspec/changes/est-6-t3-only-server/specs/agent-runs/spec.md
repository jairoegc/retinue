## REMOVED Requirements

### Requirement: An OpenCode agent can be opened as a session on a server
**Reason**: Sessions open only as front-end threads.
**Migration**: `spawn open` starts a thread and reports its title and session id.

## ADDED Requirements

### Requirement: The engine knows sessions from their own records
Each interactive session SHALL be recorded when it starts, with its id, title,
folder, agent and front-end thread, and its record SHALL say whether it is
busy. The engine SHALL list, wake and close sessions from these records,
without calling an OpenCode server.

#### Scenario: OpenCode is off
- **WHEN** the engine lists live sessions while the front-end has stopped OpenCode
- **THEN** the sessions are listed as idle

#### Scenario: A thread opened by hand
- **WHEN** the operator opens a thread in an agent's repo
- **THEN** its session is recorded with that agent

## MODIFIED Requirements

### Requirement: A session summons an agent session on the server
An OpenCode session SHALL be able to summon another session through one tool,
and SHALL NOT create it anywhere but the target's directory. The session opens
as a front-end thread, so a summon needs a task or a greeting. The tool SHALL
be a known tool to the guards, and every decision about who may be summoned
SHALL be made by the engine, not by the tool.

#### Scenario: Silent summon
- **WHEN** a summon gives no task and no greeting
- **THEN** it is refused, saying a thread needs a first message, and nothing
  opens

#### Scenario: Wrong directory refused
- **WHEN** the thread cannot start in the target's directory
- **THEN** nothing is recorded, and the conversation shows the failure

#### Scenario: Policy decided once
- **WHEN** the same target is summoned from a session and from the terminal
- **THEN** both reach the same allow-or-refuse answer, because both ask
  `spawn.py plan`

### Requirement: A hand-off of an OpenCode delegation starts from its answer
Handing off an OpenCode delegation SHALL open a front-end thread in the agent's
repo, titled `<agent>: <title>`, whose first message carries the delegated
answer and the stored session id. It SHALL NOT replay the delegated transcript.

#### Scenario: Operator wants to talk to the planner
- **WHEN** the operator asks to talk to `planner@acme` after a delegation
- **THEN** a session `planner@acme: <title>` opens in the planner's repo,
  starting from the delegated answer

### Requirement: Provider keys reach OpenCode through its login store
A provider key SHALL be entered by the operator at OpenCode's own prompt, run
in the account environment of the OpenCode the front-end starts, and SHALL NOT
pass through a command-line argument, an environment variable or a file the
engine writes.

#### Scenario: Login helper
- **WHEN** the operator runs the login helper
- **THEN** OpenCode starts in that account's environment with the operator's
  terminal attached and no key in its arguments
