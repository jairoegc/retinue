# agent-roster Specification

## Purpose
Which agents exist, their personas, homes and per-organization instances, and what each may read and write.

## Requirements

### Requirement: The roster lives in the orchestrator's repo
The operator's private instance, which is the orchestrator's repo, SHALL hold the
single roster. For each agent it records:
- an opaque id
- its role
- its persona display name
- its home repo path and organization
- the paths it may read and write
- its provider
- whether it is phone-reachable

Engine code SHALL read the roster only through the instance loader. An
agent not in the roster SHALL NOT be started or delegated to.

#### Scenario: Delegating to an unlisted agent
- **WHEN** the orchestrator is asked to delegate to an agent not in the roster
- **THEN** it refuses and lists the valid agents

#### Scenario: Engine holds no real roster
- **WHEN** the engine repo is searched for a roster
- **THEN** it contains only the example instance's roster with neutral
  agents

### Requirement: One repo per agent
Every agent SHALL have its own git repo. Personal agents SHALL live in
`~/repo/agents/<role>`. Organization-bound agents SHALL live in that
organization's folder, under the repo's own name.

#### Scenario: Adding the admin agent
- **WHEN** the admin agent is added to the roster
- **THEN** it has its own repo at `~/repo/agents/admin`, not a folder
  inside the orchestrator's repo

### Requirement: The context and planner agents have one instance per organization
The context and planner agents SHALL exist as one instance per
organization, named `context@<org>` and `planner@<org>`, each pointing to
that organization's repo.

#### Scenario: Acme instances
- **WHEN** the roster is read
- **THEN** `context@acme` is `~/repo/acme/acme-context` and
  `planner@acme` is `~/repo/acme/acme-planning`

### Requirement: Personas follow the traditional descriptions
Each persona's card in the instance's chosen cast SHALL describe its
character after its traditional description, and SHALL tie that
character to its function. For Pandemonium that means biblical or
other primary sources first, and the grimoire catalogues only when nothing fits. Persona
text SHALL NOT live in agent repos. A persona SHALL NOT change what the
agent is allowed to do.

In Pandemonium the context agents are the context agent and the planner agents are
planner.

#### Scenario: The gate's character
- **WHEN** the gate reviews a draft
- **THEN** it behaves as the accuser — it looks for what is wrong — and its
  powers are still only those in the `gate:safety-gate` spec

#### Scenario: No persona text in a repo
- **WHEN** a personal agent repo's `CLAUDE.md` is read
- **THEN** it holds the agent's role and rules but no `## Persona`
  section

### Requirement: Personas stay out of production identifiers
Persona names SHALL NOT appear in logs, bus payloads, `service.name`, or
production identifiers of any organization's code.

#### Scenario: Work in an Acme repo
- **WHEN** a delegated agent writes code in an Acme repo
- **THEN** names follow that repo's conventions, never the persona

### Requirement: The admin only drafts
The admin SHALL produce quotations, refund and reimbursement requests, emails,
reports and meeting material as drafts, through the existing mail and
calendar connectors in draft mode. It SHALL NOT send, submit or pay.

#### Scenario: Refund request ready
- **WHEN** the admin finishes a refund request email
- **THEN** it exists as a draft in the mail account and is shown to the
  operator; nothing is sent

### Requirement: Agent ids name the role, not the persona
Every roster id SHALL be `<role>@<org>`, where `<role>` is the agent's
`role` field and `<org>` is its org's folder name under the repo root.
Persona names SHALL appear only in the `persona` field and in display
text, never in an id, a folder name, a unit name or a hook path.

#### Scenario: Cast changes
- **WHEN** the operator switches to another cast
- **THEN** only display names change; ids, folders, units and sessions
  keep their names

#### Scenario: Context agent of a second org
- **WHEN** the roster lists the context agent of Globex
- **THEN** its id is `context@globex`, matching its org folder

### Requirement: Every agent's role is in the catalog
An agent's `role` SHALL name a standard or custom role of the role catalog.
Its `home` MAY be any repo: the engine's own agent repo for the role, or a
repo of the user's that fills the same role.

#### Scenario: A user's repo fills a standard role
- **WHEN** the roster binds role `docs` to a repo outside `~/repo/agents`
- **THEN** it loads, and the agent gets the `docs` manifest's defaults
