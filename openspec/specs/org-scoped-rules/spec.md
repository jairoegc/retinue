# org-scoped-rules Specification

## Purpose
Constraints attached to organization folders and applied by location, so agents don't have to remember them.

## Requirements

### Requirement: Each organization folder carries its rules
Each organization folder SHALL have one `CLAUDE.md` at its root
(`~/repo/acme/`, `~/repo/globex/`, `~/repo/personal/`) stating or
importing that organization's constraints. Acme's SHALL import the AI
usage policy from `acme-context`.

#### Scenario: Session in an Acme repo
- **WHEN** any session starts in a repo under `~/repo/acme/`
- **THEN** Acme's rules are loaded, including the AI usage policy

#### Scenario: Session in a personal repo
- **WHEN** a session starts under `~/repo/personal/`
- **THEN** Acme's CTO rules are not loaded

### Requirement: Rules are resolved by target path
When an agent acts on a file outside its own repo, the gate SHALL apply the
rules of the organization that contains the target file, not the rules of
the agent's own repo.

#### Scenario: The orchestrator reads an Acme file directly
- **WHEN** the orchestrator itself reads or writes a file under `~/repo/acme/`
- **THEN** Acme's rules apply to that action

### Requirement: Organization folders do not leak into each other
A repo SHALL sit in the folder of the organization whose rules govern it.

#### Scenario: Globex context repo
- **WHEN** the roster is read
- **THEN** Globex's context repo is under `~/repo/globex/`,
  not under `~/repo/acme/`
