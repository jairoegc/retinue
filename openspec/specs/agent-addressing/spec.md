# agent-addressing Specification

## Purpose
How agents are found and named: every repo under an org folder is an agent, and one agent can be named by roster id, by repo in the sender's org, by org/repo, or by path.

## Requirements

### Requirement: Every repo under an org folder is an agent
A folder directly under an organization folder (`~/repo/<org>/<repo>`) SHALL
be an agent: the roster agent whose home it is, or else the implicit agent
`<repo>@<org>`. A folder below it (a subfolder or a worktree of the repo)
SHALL belong to the same agent. An implicit agent SHALL have the org of its
folder, a mailbox, and the right to be spawned and to send and receive mail
under the same rules as a roster agent.

#### Scenario: An unrecruited repo sends mail
- **WHEN** a session in `~/repo/acme/shared-utils`, which the roster does
  not list, posts a question to `planner@acme`
- **THEN** the message is stored with sender `shared-utils@acme`

#### Scenario: A worktree belongs to its repo's agent
- **WHEN** a dev task's session in a worktree of
  `~/repo/acme/bridge-service` posts a message
- **THEN** its sender is `bridge-service@acme`

### Requirement: An implicit agent is not delegated to
An implicit agent SHALL NOT be delegated to: the refusal SHALL name the
`recruit.py` command for its folder. A folder outside every org folder, and
the orchestrator's own folder, SHALL NOT be an implicit agent.

#### Scenario: An implicit agent is not delegated to
- **WHEN** the orchestrator delegates to `shared-utils@acme`
- **THEN** nothing runs, and the refusal names
  `bin/recruit.py ~/repo/acme/shared-utils`

### Requirement: An agent can be named four ways
Spawn, mail and delegation SHALL accept the same name forms for an agent:
- its full id, `<repo>@<org>`
- a short id, `<repo>`, completed with the caller's org
- `<org>/<repo>`, resolved from the repo root, never from the caller's folder
- an absolute path to its folder

#### Scenario: Short id in the caller's org
- **WHEN** planner@acme posts to `bridge-service`
- **THEN** the message is addressed to `bridge-service@acme`

#### Scenario: Org-relative path from another folder
- **WHEN** planner@acme spawns `acme/bridge-service`
- **THEN** the session opens in `~/repo/acme/bridge-service`

### Requirement: A name resolves to one agent or is refused
A short id SHALL fall back to a unique match in another org, but only where
the action allows that org. A name that matches more than one agent SHALL be
refused, and the refusal SHALL list the candidates by full id. A name that
matches none SHALL be refused, and the refusal SHALL list the accepted forms.
The stored and displayed identity SHALL always be the full id.

#### Scenario: Ambiguous short id
- **WHEN** the orchestrator delegates to `context` and both `context@acme`
  and `context@globex` exist
- **THEN** nothing runs, and the refusal lists both ids

#### Scenario: Unknown name
- **WHEN** an agent posts to `bridge`
- **THEN** nothing is stored, and the refusal lists the four accepted forms
