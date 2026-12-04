# agent-instructions Specification

## Purpose
An agent's CLAUDE.md import chain can be flattened into one text for a
harness that reads a single instructions file.

## Requirements

### Requirement: An agent's instruction chain can be flattened
The engine SHALL flatten a `CLAUDE.md` into one text in which every line
holding only `@<path>` is replaced by the flattened content of the imported
file, in order. `~` SHALL expand to the home directory and a relative path
SHALL be relative to the importing file. Lines inside a code fence SHALL be
left as written. The flattening SHALL fail with a named error, and produce no
output, on a missing or unreadable import, on a cycle, and when the chain is
deeper than five hops.

#### Scenario: Imports are inlined in order
- **WHEN** a file imports two files, one of which imports a third
- **THEN** the output holds the first file's text, the third's text, the second's text, in reading order

#### Scenario: Missing import
- **WHEN** an imported file does not exist
- **THEN** flattening fails naming the importing file, the line and the path

#### Scenario: Cycle
- **WHEN** a file imports itself directly or through others
- **THEN** flattening fails naming the cycle

#### Scenario: Import-looking line in a code fence
- **WHEN** a line `@something` sits inside a code fence
- **THEN** it is kept as text and nothing is imported

### Requirement: A flattened mirror can be published and checked
The engine SHALL write the flattened text of a `CLAUDE.md` as an `AGENTS.md`
that begins with a generated-mirror marker, and SHALL report, without writing,
whether an existing mirror is missing or differs from what would be generated.
`doctor` SHALL warn on a stale mirror in a roster agent's repo and name the
regenerate command.

#### Scenario: Fresh mirror
- **WHEN** the mirror equals the flattened `CLAUDE.md` under the marker
- **THEN** the check passes

#### Scenario: Stale mirror
- **WHEN** `LEARNED.md` changed after the mirror was written
- **THEN** the check fails and doctor warns with the regenerate command

#### Scenario: Missing mirror
- **WHEN** a repo has `CLAUDE.md` but no `AGENTS.md`
- **THEN** `--check` reports it missing and doctor says nothing (a mirror is optional)

### Requirement: The orchestrator's roster table is generated from the roster
The engine SHALL render the orchestrator's roster table from the roster
into a marked block of the instance's `CLAUDE.md`. Each agent whose role
is not a dev-task role SHALL get one row with its id and its roster
description. Dev-task agents SHALL be listed compactly, one row per org
that names their ids. Text outside the markers SHALL NOT change.

#### Scenario: Every non-developer agent is listed
- **WHEN** the roster has 10 agents outside the developer role across
  three orgs
- **THEN** the rendered block has 10 agent rows, each with the agent's id
  and description

#### Scenario: Developers are compact
- **WHEN** an org has eight developer agents
- **THEN** the block has one row for that org's developers, naming all
  eight ids

#### Scenario: Missing description
- **WHEN** an agent outside the developer role has no description
- **THEN** rendering fails, names the agent, and writes nothing

### Requirement: A stale roster table is reported
The engine SHALL report, without writing, whether the marked block differs
from what the roster would render. The doctor's `instructions` area SHALL
report a stale or missing block as amber, with the regenerate command as
a fix that is not marked safe, because it edits a tracked file.

#### Scenario: Agent added, table not regenerated
- **WHEN** an agent is added to the roster and the block is not
  regenerated
- **THEN** the check exits non-zero, and the doctor's `instructions` area
  is amber, naming the regenerate command

#### Scenario: No markers
- **WHEN** the instance's `CLAUDE.md` has no roster markers
- **THEN** the `instructions` area is amber and says the block is missing
