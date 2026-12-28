# agent-manifest Specification

## Purpose
An agent repo describes itself in `agent.json`, so it works alone in any
harness, can be shared, and can be recruited into a retinue team without
the operator restating its tools, limits and persona in the roster.

## Requirements

### Requirement: The manifest
An agent repo MAY hold `agent.json` at its root. It SHALL hold `schema`
(integer, `1`), `name` (the repo part of a suggested agent id) and either
`role` (a catalog role) or `role_md` (a path in the repo to the repo's own
role text), never both. With `role_md` it MAY hold `role_flags`, with
`persona`, `devtask` and `always_on` as true or false; `role_flags` with
`role` SHALL be refused.

#### Scenario: Valid manifest
- **WHEN** a repo's `agent.json` has `schema` 1, `name` `expenses` and
  `role_md` `ROLE.md`, and `ROLE.md` exists
- **THEN** the manifest loads

#### Scenario: Neither role nor role text
- **WHEN** `agent.json` has no `role` and no `role_md`
- **THEN** loading fails, saying one of them is required

#### Scenario: Both role and role text
- **WHEN** `agent.json` has `role` and `role_md`
- **THEN** loading fails, saying to give one, not both

#### Scenario: Flags for a catalog role
- **WHEN** `agent.json` has `role` `docs` and `role_flags`
- **THEN** loading fails: a catalog role's flags are the catalog's

### Requirement: The manifest holds only known keys
The manifest MAY hold `description`; `defaults` with `toolsets`, `skills`,
`allowed_tools`, `max_turns`, `tier`, `harness`; `requires` with `clis`,
`mcp` (server names) and `python` (a project file path); `owns` (paths in
the repo the agent writes); `gated_scripts` (repo paths, each with its free
subcommands); and `persona` with `name`, `epithet`, `glyph`, `colour`.
Unknown keys SHALL be refused, naming the key and the file.

#### Scenario: Unknown key
- **WHEN** `agent.json` holds a key `persona_override`
- **THEN** loading fails, naming the key and the file

#### Scenario: Gated script outside the repo
- **WHEN** `gated_scripts` names a path that is not inside the repo
- **THEN** loading fails, naming the path

### Requirement: Standalone contract
An agent repo with a manifest SHALL work when opened directly in Claude
Code or OpenCode on a machine with no retinue: its instructions, skills
and scripts SHALL NOT reference the engine's path, the instance pointer,
roster keys or another agent's repo. Data the user supplies SHALL live in
a git-ignored folder the manifest's `owns` lists, with an `example/`
folder showing its shape. Doctor SHALL report a recruited agent repo that
breaks the contract, naming the file and line.

#### Scenario: Engine reference
- **WHEN** a recruited repo's script reads `~/.config/retinue/instance/bin`
- **THEN** doctor reports that file and line as a standalone-contract
  breach

#### Scenario: Opened without retinue
- **WHEN** a user clones an agent repo with a manifest and opens it in
  Claude Code, with no retinue installed
- **THEN** its instructions and skills load and its scripts run, with no
  error about a missing engine or instance

### Requirement: Manifest defaults are frozen at recruit
Recruiting an agent repo SHALL copy the manifest's role, `role_flags`,
`defaults` and `gated_scripts` into its roster entry; recruiting again
SHALL refresh exactly those keys and keep every other key. At load the
effective settings SHALL be the role's defaults, then the roster entry; a
manifest's `defaults` SHALL NOT be merged live. Doctor SHALL report a
manifest that differs from its roster copy.

#### Scenario: Agent raises its own turn cap
- **WHEN** an agent edits its `agent.json` to set `max_turns` 400
- **THEN** its runs keep the roster's cap and doctor reports the drift
  until the operator recruits it again

#### Scenario: Recruit copies the defaults
- **WHEN** the manifest lists toolset `web-research` and the operator
  recruits the repo
- **THEN** the roster entry lists `web-research` and the agent has it

### Requirement: A repo's own role takes its flags from the roster copy
A `role_md` role's flags SHALL be the roster entry's `role_flags` copy; a
flag the copy leaves out is off, except `persona`, on when the manifest
gives a `persona`. The roster entry SHALL name the manifest's role, or the
agent is refused.

#### Scenario: Agent makes itself a developer
- **WHEN** an agent with `role_md` edits its `agent.json` to set
  `role_flags.devtask` true
- **THEN** `devtask.py` still refuses it and doctor reports the drift in
  `role_flags` until the operator recruits it again

### Requirement: Operator settings live only in the roster
The roster SHALL remain the only place for `home`, `org`, providers,
`trusted_mcp`, read and write scope and a persona override; a manifest
holding any of them SHALL be refused.

#### Scenario: Trust in a manifest
- **WHEN** `agent.json` holds `trusted_mcp`
- **THEN** loading fails: trust is the operator's, given only in the
  roster

### Requirement: Gated scripts can only add gating
A manifest's `gated_scripts` SHALL only add approval to calls of that
repo's own scripts; it SHALL NOT free any call another gate rule asks for
or denies. The gate SHALL read them for the recruited agent alongside the
other gated-script tables (through the instance today, through the gate's
policy after `gate-standalone`), as the union of the roster's copy and
the live manifest: a subcommand is free only if both free it.

#### Scenario: Manifest gates its own sender
- **WHEN** the admin manifest gates `skills/expenses/scripts/mail.py`
  with `draft` free and an agent runs `mail.py send`
- **THEN** the gate asks for approval with a draft id

#### Scenario: Manifest tries to free a push
- **WHEN** a manifest lists `git` with `push` free
- **THEN** loading fails: the path is not inside the repo, and a push
  stays gated

### Requirement: Requirements are checked
Doctor SHALL check, for each recruited agent with a manifest, that every
`requires.clis` entry is on the PATH and every `requires.mcp` server is
configured for that agent's harness, and SHALL report each missing one
with the agent and the name.

#### Scenario: Missing CLI
- **WHEN** a manifest requires `soffice` and it is not on the PATH
- **THEN** doctor reports the agent and `soffice`
