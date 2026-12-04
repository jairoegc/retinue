# engine-instance Specification

## Purpose
The split between the engine, which is generic code, and the private instance,
which holds the operator's roster, profile, approvals and state. The engine
finds one instance through one pointer and holds no operator data, so it can
be run or published on its own.

## Requirements

### Requirement: The engine is its own repo with clean history
The engine SHALL live in its own git repo, `~/repo/agents/retinue`,
licensed AGPL-3.0, whose history starts from a cleaned tree. It SHALL
NOT be created from, forked from, or pushed with the history of the
operator's instance repo. A file SHALL enter the engine only after it
passes the no-leak check.

#### Scenario: Seeding the engine
- **WHEN** the engine repo is created
- **THEN** its first commit holds only cleaned files and a `LICENSE`
  with AGPL-3.0, and `git log` shows no commit from the orchestrator's repo

### Requirement: The engine finds one private instance through one pointer
The engine SHALL locate the operator's instance only through
`~/.config/retinue/instance`, a symlink to the instance repo. When the
pointer is missing or broken, every entry point SHALL refuse to run with a
message naming the pointer and how to create it, and SHALL NOT fall back
to built-in names.

#### Scenario: Pointer missing
- **WHEN** `delegate.py` runs and `~/.config/retinue/instance` doesn't exist
- **THEN** it exits non-zero, saying the instance pointer is missing and
  how to create it

#### Scenario: Timer run
- **WHEN** a systemd unit starts the morning-brief job
- **THEN** the same pointer resolves the instance, with no environment
  variable needed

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

### Requirement: Engine code knows roles, not names
No file in the engine repo SHALL contain an identifier from the
instance's deny-list: persona names, operator name, company and org
names, hostnames, project keys. Agents SHALL be addressed by opaque roster
id or by role. A check SHALL fail when a deny-listed identifier appears
anywhere in the engine repo.

#### Scenario: A persona name slips into a prompt
- **WHEN** a developer writes "You are the orchestrator" into the engine's `bin/brief.py`
- **THEN** the no-leak check fails and names the file and line

#### Scenario: No instance on the machine
- **WHEN** the engine's tests run where no instance pointer exists
- **THEN** the no-leak and golden checks are skipped with a reason, and
  every other test runs against the example instance

### Requirement: The operator sees no change
Every operator-visible render SHALL be byte-identical to its render
before the split, with the operator's instance loaded. That covers the
delegation note, hand-off note, brief prompts, check and report prompts,
session titles, and systemd unit names. Unit file contents SHALL differ
only in the engine's path. Goldens of those renders SHALL live in the
instance.

#### Scenario: Monday brief after the split
- **WHEN** the 04:00 brief runs on the split code
- **THEN** its session is titled as before, its prompts match the
  goldens, and the existing morning-brief timer still
  triggers it

### Requirement: Organizations are private by default
An org SHALL count as `private` unless the instance marks it otherwise.
The loader SHALL expose each org's class to the engine.

#### Scenario: Org without a class
- **WHEN** the instance lists org `globex` with no IP class
- **THEN** the loader reports `globex` as `private`

### Requirement: The orchestrator runs from the instance with engine instructions
The engine SHALL ship role-generic orchestrator instructions. The
instance's `CLAUDE.md` SHALL import them and add the persona and named
roster. The orchestrator's sessions, services and timers SHALL run in the
instance repo and reach engine code through a `bin` symlink.

#### Scenario: Engine instructions change
- **WHEN** the engine's orchestrator instructions are edited
- **THEN** the next session in the instance repo picks up the edit with no
  change to the instance

### Requirement: The instance names the OpenCode binary
The instance MAY name the OpenCode executable in `instance.json` under
`opencode.bin`, as an absolute path or one starting with `~`. The engine
SHALL resolve the executable in one place: the configured path when it is
set, else the first `opencode` on PATH.

#### Scenario: Binary only under a versioned folder
- **WHEN** `instance.json` sets `opencode.bin` to a path under a versioned
  folder and no `opencode` is on PATH
- **THEN** a shell delegation to an OpenCode agent and opening an OpenCode
  session both run that binary

#### Scenario: No configuration
- **WHEN** `instance.json` has no `opencode.bin` and `opencode` is on PATH
- **THEN** every entry point runs the PATH binary, as before

#### Scenario: Configured path missing
- **WHEN** `opencode.bin` names a file that does not exist or is not
  executable
- **THEN** the entry point refuses naming that path, and does not fall back
  to PATH silently

### Requirement: Every OpenCode entry point uses the one resolution
Delegation, opening a session, the server, the account wrapper and the unit
installer SHALL all use the engine's single resolution of the OpenCode
binary. An explicit `--opencode-bin` argument, where an entry point has one,
SHALL take precedence. When nothing resolves, the entry point SHALL refuse
naming both `opencode.bin` in `instance.json` and PATH. The unit installer
SHALL write an absolute path into the unit, never a bare command name.

#### Scenario: Nothing resolves
- **WHEN** `opencode.bin` is unset and `opencode` is not on PATH
- **THEN** the entry point exits non-zero naming `opencode.bin` in
  `instance.json` and PATH as the two ways to fix it

#### Scenario: Explicit flag
- **WHEN** the server is started with `--opencode-bin <path>`
- **THEN** it runs that path, whatever the instance names

#### Scenario: Installing the unit
- **WHEN** the unit is installed without `--opencode-bin`
- **THEN** its command line carries the resolved absolute path

### Requirement: Every engine script reads the roster through the instance loader
An engine script that reads the roster SHALL read it through the instance
loader, so it sees each agent with its toolsets expanded and its role
defaults applied, and fails the same way on an invalid roster. No engine
script SHALL parse the roster file on its own.

#### Scenario: Phone units for an agent with role defaults
- **WHEN** the phone units are installed for an agent whose harness or
  tools come from its role's defaults or its toolsets
- **THEN** the installer sees the same agent a delegation sees

#### Scenario: Invalid roster
- **WHEN** the roster names an unknown toolset and the phone status is
  asked for
- **THEN** the command fails with the instance loader's error naming the
  agent and the toolset, not with a later key or type error

### Requirement: Shared runtime has one home, with old import paths kept for one release
The paths, the engine error type, the building of a child process's
environment and the choice of harness SHALL each be defined once, in one
shared engine module that the delegation and session commands also use.
Names that other modules imported from the delegation or session command
SHALL keep resolving there for one engine release after the move, to the
same objects. Moving them SHALL NOT change any command line, child
environment, message or exit code.

#### Scenario: An older caller after the move
- **WHEN** a script still imports the engine error type from the
  delegation command
- **THEN** it gets the same class the shared module defines, and catching
  it catches errors raised anywhere in the engine

#### Scenario: Pinned calls are unchanged
- **WHEN** the engine's characterization tests and the operator-visible
  goldens run on the moved code
- **THEN** they pass without edits

### Requirement: The instance scopes CLIs to orgs
The instance MAY carry `scoped_clis`, an object mapping a CLI's program
name to the list of org folders whose sessions may run it. The loader SHALL
reject a value that is not that shape, or an org the instance does not
list. A missing key SHALL leave every CLI unscoped. The engine SHALL hold
no CLI or org name for this; the instance supplies both.

#### Scenario: Valid key
- **WHEN** `instance.json` has `"scoped_clis": {"twg": ["acme", "globex"]}`
  and both orgs are in `orgs`
- **THEN** the instance loads and the gate scopes `twg` to those orgs

#### Scenario: Org typo
- **WHEN** `scoped_clis` lists `"acmee"`, which is not an org of the
  instance
- **THEN** loading fails with a message naming `scoped_clis` and the org

#### Scenario: Key absent
- **WHEN** `instance.json` has no `scoped_clis`
- **THEN** no CLI is scoped and the gate behaves as before

### Requirement: The engine generates the gate policy
The engine SHALL generate the gate's policy from the roster, the grants,
the state-file owners, the engine's own gated scripts (today hard-coded
in the external-write guard), agent manifests' gated scripts, scoped CLIs, the
delegated-run marker and the display names, and SHALL regenerate it after
every change to those inputs. Generation SHALL be atomic. When an input
cannot be read, the previous policy SHALL stay in force and doctor SHALL
report the failure. Nothing but the engine SHALL write the policy, and the
secrets guard SHALL deny gated tool calls that write it.

#### Scenario: Roster change
- **WHEN** the operator recruits an agent repo
- **THEN** the policy lists its folder before its first session

#### Scenario: Engine scripts stay gated
- **WHEN** the policy is generated and an agent runs `bin/learn.py file`
- **THEN** the call is asked for, as before the move, and
  `bin/learn.py review` passes

#### Scenario: Broken manifest
- **WHEN** a recruited repo's `agent.json` stops parsing
- **THEN** the next policy written gates that repo's scripts from the
  roster's frozen copy of its manifest, or, with no copy, marks the folder
  unreadable so every script call into it is gated; doctor names the
  manifest

#### Scenario: Agent edits the policy
- **WHEN** a gated session writes to the policy file
- **THEN** the call is denied

### Requirement: The engine ships the retinue plugin for OpenCode
The engine SHALL ship its OpenCode tools (spawn, close, message, inbox,
await, task, knowledge), the persona context and session context as a
plugin separate from the gate's. The retinue plugin SHALL refuse to load,
with a logged reason, when the gate plugin is not loaded first.

#### Scenario: Gate plugin missing
- **WHEN** OpenCode's config lists the retinue plugin but not the gate's
- **THEN** the retinue plugin does not register its tools and logs why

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
