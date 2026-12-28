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
report the failure.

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

### Requirement: Only the engine writes the gate policy
Nothing but the engine SHALL write the policy, and the secrets guard SHALL
deny gated tool calls that write it.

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

### Requirement: Products run from read-only tagged installs
`bin/install.py <product> <tag>` SHALL copy a tagged release of a product
(the engine, the gate, the pets or a cast) from its source repo into
`<opt>/<product>/<version>/` (default `~/.local/opt/<product name>/`),
with a marker naming the tag and commit, and SHALL make it read-only. It
SHALL refuse an existing version folder and a name that is not a release
tag (`v<major>.<minor>.<patch>`). A per-product `current` link SHALL name
the adopted version.

#### Scenario: Installing twice
- **WHEN** a version is already installed
- **THEN** install refuses and leaves the folder as it is

### Requirement: The instance records adopted versions in release.json
The instance SHALL hold `release.json`:
`{"opt", "products": {<name>: {version, commit, source, dev, history}}}`.
It SHALL be checked on read and written atomically. The gate's folder
SHALL resolve as `$RETINUE_GATE_DIR`, else the one `release.json` adopts
(its `dev` checkout or `<opt>/gate/current`), else the folder beside the
engine. The engine's `gate.pin.json` SHALL stay as the gate version the
engine works with.

#### Scenario: Malformed release.json
- **WHEN** `release.json` is not valid
- **THEN** the gate resolves to the folder beside the engine and the
  doctor is red

### Requirement: Adopting is a canary, a flip and a record
`bin/adopt.py <product> <version>` SHALL install the version if missing,
run the product's canary, and only then move `current` atomically and
record the version in `release.json`, with the one it replaces in
`history`. A failed canary SHALL leave `current` and `release.json`
unchanged.

#### Scenario: Canary fails
- **WHEN** the new engine's delegation fails in the sandbox
- **THEN** adopt exits non-zero, names the failed step, and the engine
  that ran before still runs

### Requirement: Adopt refuses a gate and engine that don't pair
Adopt SHALL refuse a gate whose `VERSION` differs from the engine's pin,
and an engine whose pin differs from the adopted gate.

#### Scenario: Engine ahead of the gate
- **WHEN** an engine pinning gate 0.3.5 is adopted while gate 0.3.4 is
- **THEN** adopt refuses and names the command that adopts both:
  `adopt.py engine <version> --with-gate 0.3.5`

### Requirement: An engine that moves the pin is adopted with its gate
`bin/adopt.py engine <version> --with-gate <version>` SHALL adopt the
engine and the gate it pins as one step: both installed if missing, the
gate's canary, then the engine's canary against the new gate, then both
flips (the gate first) and one `release.json` write. A pin that names
another gate, or any failed canary, SHALL leave both `current` links and
`release.json` unchanged. `--with-gate` SHALL be refused with any other
product or without an engine version.

#### Scenario: Pin bump
- **WHEN** engine 0.1.2 pins gate 0.3.5 and engine 0.1.1 with gate 0.3.4
  runs
- **THEN** `adopt.py engine v0.1.2 --with-gate v0.3.5` runs both canaries
  and flips both, and `release.json` records 0.3.4 and 0.1.1 in history

#### Scenario: The engine canary fails against the new gate
- **WHEN** the gate canary passes and the engine canary fails
- **THEN** neither `current` moves and `release.json` is unchanged

### Requirement: Rollback and dev checkouts
`--previous` SHALL adopt the last recorded version the same way, canary
included. `--dev <dir>` and `--no-dev` SHALL set and clear a product's
`dev` checkout.

#### Scenario: Rollback
- **WHEN** the operator runs `adopt.py gate --previous`
- **THEN** the previous gate's canary runs, `current` flips back, and the
  version rolled back from goes into `history`

### Requirement: Adopt restarts only on request
Adopt SHALL restart units only with `--restart`, and the OpenCode server
only with `--restart-server` as well, because that ends live sessions.

#### Scenario: The server is not restarted unasked
- **WHEN** an engine is adopted without `--restart-server`
- **THEN** adopt prints the restart to run and restarts nothing that would
  end live sessions

### Requirement: Each product has its canary
Before a flip, adopt SHALL run the product's canary: for the gate, the
OpenCode gate canary on the new install; for the cast, every card parses;
for pets, the pulse loads; for the engine, the sandboxed engine canary.

#### Scenario: A cast card that doesn't parse
- **WHEN** a cast version has a card that doesn't parse
- **THEN** adopt refuses it and `current` stays

### Requirement: The engine canary runs sandboxed and proves the gate
The engine canary SHALL run under bwrap with no network, secrets hidden,
and scratch config, state, data, gate policy and instance copy outside
`/tmp`. In it the new engine SHALL check the instance, write the gate
policy, run the doctor's instance area and delegate once to the doctor
agent, answered by the canary stub through the gate in use now. The
delegation's own push SHALL come back denied by that gate.

#### Scenario: The push failed for another reason
- **WHEN** the stub's push comes back as a git error, not the gate's deny
- **THEN** the canary fails: the gate was not proven

### Requirement: Old versions are pruned on request
`bin/install.py prune [--keep N]` SHALL remove all but the newest N
installed versions of each product (default 3), by version number. It
SHALL never remove the version `current` points to, nor a folder install
did not make. `--dry-run` SHALL list without removing.

#### Scenario: Current is the oldest
- **WHEN** gate 0.3.3 to 0.3.6 are installed, `current` is 0.3.3, and
  `prune --keep 1` runs
- **THEN** 0.3.4 and 0.3.5 are removed; 0.3.3 and 0.3.6 stay

### Requirement: The engine carries no gate of its own
The engine SHALL ship no copy of the gate. A script that runs a guard or
writes the gate policy SHALL fail naming the fix when no gate is found;
one that runs no guard SHALL start without a gate. The doctor SHALL be red
when no gate is found.

#### Scenario: No gate adopted or beside the engine
- **WHEN** neither `$RETINUE_GATE_DIR`, `release.json` nor the folder
  beside the engine holds a gate
- **THEN** the policy writer fails saying to adopt one or set
  `RETINUE_GATE_DIR`, the ledger still reports, and the doctor is red

### Requirement: What the engine generates names current
When the engine is adopted, the paths the engine writes into the OpenCode,
health and spend units, the gate policy's mailbox script, and engine
skill links SHALL go through `<opt>/engine/current`, unresolved. Adopting
a new version SHALL be a flip and a restart, with nothing re-rendered.

#### Scenario: Adopt then roll back
- **WHEN** the engine moves from 0.2.0 to 0.3.0 and back
- **THEN** no unit file, link or policy changes; each restart runs the
  version `current` names

### Requirement: A running process stays on one version
A running engine process SHALL resolve its own files from its real
folder, not through `current`.

#### Scenario: Flip during a run
- **WHEN** `current` flips while a delegation runs
- **THEN** that delegation finishes on the version it started with

### Requirement: Generated paths fall back to the running engine
With no engine adopted, or when `release.json` is malformed or `current`
is missing, generated paths SHALL name the running engine.

#### Scenario: Broken current
- **WHEN** `release.json` adopts an engine but `current` points at nothing
- **THEN** units and the policy name the running engine's folder
