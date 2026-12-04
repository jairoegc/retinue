# retinue-learn Specification

## Purpose
The learn skill: turns a session's lessons into reviewed edits in the repo that
owns them, on demand and after each archive. Lines pass the gate, land on
learn branches that are never pushed by the skill, and reach every session
once merged.

## Requirements

### Requirement: The learn skill runs only in retinue repos
The engine SHALL ship a `learn` skill, linked into the instance and each
personal agent repo as `.claude/skills/learn`. It SHALL NOT be installed
user-level. It SHALL refuse to run in a developer agent's repo or in any
folder that isn't a roster agent's home.

#### Scenario: Asked to learn in a company repo
- **WHEN** the operator says "learn" in a session in `bridge-service`
- **THEN** no learn skill is offered there, and that repo learns through
  its company's lifecycle

### Requirement: Learn runs on demand and after every archive
The skill SHALL run when the operator asks in any retinue session: the
orchestrator's, or a standalone session with another retinue agent. The
orchestrator SHALL also run it after each `/opsx:archive` completes, for
that change.

#### Scenario: Archive in the orchestrator
- **WHEN** the operator archives a change
- **THEN** the orchestrator runs learn for that change's work, and reports
  the lessons it found and where each went

### Requirement: Each lesson goes to the repo that owns it
The skill SHALL give each lesson one destination:
- **the instance's `LEARNED.md`:** the instance or how the operator runs
  the retinue
- **that agent's `LEARNED.md`:** one agent's job
- **an engine issue draft:** the engine as a product
- **skipped:** an operator preference, left to auto-memory; a company's
  work, left to that company's lifecycle; or anything already captured
  elsewhere

The engine SHALL never be edited by learn.

#### Scenario: A lesson about the engine
- **WHEN** a session shows that a migration missed literal paths in an
  agent repo
- **THEN** learn writes an engine issue draft, and changes no engine file

#### Scenario: A preference
- **WHEN** a lesson is "the operator means their own session by resume"
- **THEN** learn writes nothing for it

### Requirement: The gate clears every learned line
Before any line is written, the gate SHALL classify the candidate lines
in one call. Only lines classed public or internal for the `agents` org
SHALL be written. Every dropped line SHALL be reported to the operator
with its reason. If the gate cannot be reached, nothing SHALL be written.

#### Scenario: Company detail in a lesson
- **WHEN** a standalone admin session's lesson names a client's invoice
  format
- **THEN** the gate classes it client, the line is dropped, and the
  operator is told why

### Requirement: Each agent writes only its own repo
A lesson for another agent SHALL be handed to that agent by delegation,
and that agent SHALL write and commit it in its own repo. The orchestrator
SHALL write only the instance.

#### Scenario: A lesson about the gate found by the orchestrator
- **WHEN** the orchestrator's session shows a gate rule worth keeping
- **THEN** it delegates the line to the gate agent, which commits it to
  its own `LEARNED.md`

### Requirement: Learned lines are committed to learn branches and reviewed in batches
Each write SHALL be committed automatically to `learn-<YYYYMMDD>`, with
the date in the operator's time zone, branched from the repo's `dev` in a
worktree. It SHALL never switch the repo's own checkout, and SHALL never
be pushed. On request, the orchestrator SHALL review every open learn
branch with the operator, line by line: keep, drop, edit, or fold the
line into the repo's `CLAUDE.md`. A reviewed branch SHALL then merge into
`dev`.

#### Scenario: Another session is using the repo
- **WHEN** learn commits to the instance while the instance's checkout
  is on another session's branch
- **THEN** the commit lands on `learn-<date>` in a worktree, and the
  checkout's branch and files are untouched

#### Scenario: Fold during review
- **WHEN** the operator folds a learned line
- **THEN** it moves into the repo's `CLAUDE.md` rules and leaves
  `LEARNED.md`

### Requirement: Learned lines are loaded by every session
Each retinue repo's `CLAUDE.md` SHALL import its `LEARNED.md`, so every
session in that repo loads its learned lines.

#### Scenario: New session in the gate repo
- **WHEN** a session starts in `~/repo/agents/gate`
- **THEN** the gate's learned lines are part of its instructions

### Requirement: Engine issues are filed only with approval
Engine issue drafts SHALL live in the instance and SHALL carry no persona
or company names. Filing a draft SHALL be an external write to the
private remote `personal/retinue`, gated by the operator's
`approve <id>`. A filed draft SHALL record its issue URL.

#### Scenario: Filing the first issue
- **WHEN** the operator asks to file a draft
- **THEN** the gate blocks the `gh issue create` call with a draft id,
  and the issue is created only after `approve <id>`
