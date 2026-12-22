# Spec Delta

## ADDED Requirements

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
