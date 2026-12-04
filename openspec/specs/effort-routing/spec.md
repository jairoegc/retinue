# effort-routing Specification

## Purpose
How much effort a piece of work gets, and where it goes: dev tasks sized so a fresh session can resume them, closed with their risk and evidence, stopped after two failed attempts, failed over to another provider only when that provider can help, and an always-on instruction budget that keeps every turn cheap.

## Requirements

### Requirement: Dev tasks are sized by a resume test
Every dev-task prompt SHALL tell the agent to size the work by a resume
test: small work is understood, contained, and resumable from the request
plus `git diff`, and is done as commits on the branch with tests; work
that fails the test is an OpenSpec change. File or line counts SHALL NOT
decide the size.

#### Scenario: A one-line fix
- **WHEN** a dev task asks for a contained, understood fix
- **THEN** the agent commits it with a test and opens no OpenSpec change

### Requirement: Dev tasks close with risk and evidence
Every dev-task prompt SHALL require a closing block with: a `Risk:` line
naming the matching items of six (irreversible data, security, consumed
contracts, concurrency, delivery or environment, no test would catch a
regression) or `none`; the verified outcome with the command or evidence
observed; the checks failed or pending; and the next step. Any task
matching a risk item SHALL stay on the session's own model, never a
cheaper subagent.

#### Scenario: Closing without evidence
- **WHEN** an agent reports a task done
- **THEN** its report names what it observed, or says the task is not done

### Requirement: Two failed attempts end in a partial report
A worker that fails the same check twice SHALL stop and report
`status: partial` with what it tried and what it saw, instead of trying a
third time.

#### Scenario: A test keeps failing
- **WHEN** a subagent's change fails the suite after two corrections
- **THEN** it returns `status: partial` and the parent decides the next
  hypothesis

### Requirement: Failover only when another provider can help
A delegated run whose model call fails SHALL move to the next provider
only for quota, billing, authentication, rate-limit, overload or
unavailability errors. Context-length, invalid-request and content-policy
errors SHALL stop the run with the error. An error the engine cannot
classify SHALL fail over as before.

#### Scenario: A prompt too long for the model
- **WHEN** a delegated run fails with a context-length error
- **THEN** no other provider is tried and the error is reported

#### Scenario: A spent quota
- **WHEN** a delegated run fails with a quota error
- **THEN** the next allowed provider is tried

### Requirement: The always-on instructions have a byte budget
The instance SHALL record a byte budget for the orchestrator's flattened
instructions (`instructions.max_bytes`). `agents_md.py --check` SHALL fail
over budget, and the doctor's instructions area SHALL turn amber. Rarely
used procedures SHALL live in on-demand cards, each named in the core with
its trigger, and the doctor SHALL report a named card that does not exist.

#### Scenario: A rule grows the core past budget
- **WHEN** an edit makes the flattened instructions exceed the budget
- **THEN** the check fails, naming the size and the budget
