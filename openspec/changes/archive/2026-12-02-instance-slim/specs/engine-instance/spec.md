# Spec Delta

## MODIFIED Requirements

### Requirement: Everything personal lives in the instance
The instance SHALL hold everything personal that is configuration or
history. Machine-local runtime state SHALL live in the engine's state
folder, not the instance. The engine repo SHALL contain none of either,
only a generic example instance. Persona cards SHALL live in the cast
repo, which is neither engine nor instance.

#### Scenario: What the instance holds
- **WHEN** the instance is listed
- **THEN** it holds the operator profile (display name, time zone, orgs
  with their IP class), the roster with per-agent persona name overrides,
  provider approvals and budget, role bindings, the brief's sources,
  preferences and prompt texts, the unit prefix, the choice of cast by
  path, grants, an identifier deny-list, golden renders, its own OpenSpec
  changes and archive, and no runtime state

#### Scenario: Operator changes time zone
- **WHEN** the instance profile's time zone changes
- **THEN** brief dates, schedule examples and usage-report days follow it
  with no engine edit

#### Scenario: Operator switches cast
- **WHEN** the instance's `cast` path changes from `pandemonium` to
  `office`
- **THEN** the next session of every agent speaks with the office card,
  with no engine or agent-repo edit

## ADDED Requirements

### Requirement: Runtime state is in the state folder
Every engine script SHALL read and write sessions, spawned sessions,
delegations, the schedule, dev tasks, health, ledgers, brief runs and
knowledge proposals only under the engine's state folder. Doctor SHALL
report any such file found under the instance after the move, naming it.

#### Scenario: Second machine
- **WHEN** the operator clones the instance onto a second machine
- **THEN** no session, schedule or health of the first machine comes
  with it

#### Scenario: Leftover file
- **WHEN** `shared-context/devtasks.json` still exists in the instance
  after the move
- **THEN** doctor reports it with the fix

### Requirement: Specs live with what they specify
Each OpenSpec capability SHALL live in the repo whose behaviour it
states: the engine, the gate, the pets, the casts, or an agent repo. The
instance SHALL keep only capabilities about itself, its own changes and
the archive. No capability SHALL have two homes.

#### Scenario: Gate spec
- **WHEN** someone looks for the gate's approval rules
- **THEN** they are in the gate repo's `openspec/specs/`, and the
  instance has no copy

#### Scenario: Moved spec is clean
- **WHEN** a capability moves to a repo that may be published
- **THEN** it passes that repo's leak check before the instance removes
  its copy
