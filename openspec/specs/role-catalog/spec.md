# role-catalog Specification

## Purpose
Roles are data: the engine ships standard roles and an instance adds custom
ones, so no engine code compares a role to a literal name.

## Requirements

### Requirement: Roles live in a catalog
The engine SHALL ship standard roles as `roles/<role>/role.json`, with
optional `role.md` and `template/`. An instance MAY add custom roles in its
own `roles/<role>/` folder. Engine code SHALL read roles only through the
catalog loader, which resolves names in the order instance, engine; there
is no packs source.

#### Scenario: Custom role
- **WHEN** the instance has `roles/finance/role.json` and a roster agent has
  role `finance`
- **THEN** the roster loads and the agent uses that manifest

#### Scenario: Custom role reuses an engine name
- **WHEN** the instance defines a role named like a standard one and
  `instance.json` `overrides` does not list it
- **THEN** loading fails, naming the role

#### Scenario: Declared override
- **WHEN** the instance defines a role named like a standard one and
  `overrides` lists `role:<name>`
- **THEN** the instance's role is used

#### Scenario: Role from a pack
- **WHEN** `instance.json` still lists `packs`
- **THEN** loading fails, saying packs are retired and that the role
  belongs in the agent repo's `agent.json`

### Requirement: An agent repo may carry its own role
A recruited agent repo whose manifest has `role_md` SHALL define a role for
that agent only, named after the manifest's `name`, with the flags the roster
entry's `role_flags` copy gives (see agent-manifest). The engine SHALL NOT
ship an `admin` role: the admin agent repo carries it.

#### Scenario: Role carried by the agent repo
- **WHEN** the fleet repo's `agent.json` has `name` `fleet` and `role_md`
  `ROLE.md`
- **THEN** `fleet@acme` uses that role text, and no other agent can

#### Scenario: Agent role named like a catalog role
- **WHEN** a manifest with `role_md` has `name` `planner`
- **THEN** loading fails, naming the agent and the catalog role

#### Scenario: The admin owns its role
- **WHEN** the admin repo's `agent.json` has `name` `admin`, `role_md`
  `ROLE.md` and `role_flags` `persona` true, and the engine ships no
  `roles/admin`
- **THEN** `admin@agents` loads with role `admin`, its persona card, its
  pet look and its grants as before, and no clash is reported

### Requirement: Unknown roles are refused
The instance loader SHALL refuse a roster agent whose `role` is not in the
catalog. The error SHALL name the agent and list the valid roles.

#### Scenario: Typo in a roster role
- **WHEN** an agent has role `devloper`
- **THEN** loading fails naming that agent and listing valid roles

### Requirement: Manifest flags replace role literals
The manifest SHALL declare `persona` (the agent has a cast card),
`devtask` (it can run dev tasks and is skipped by org-level agent lists) and
`always_on` (the phone and doctor never stop it). Engine code SHALL read
these flags, never a role name.

#### Scenario: A custom worker role
- **WHEN** a custom role has `persona: false` and `devtask: true`
- **THEN** it gets no cast card, and `devtask.py` accepts its agents

### Requirement: Role defaults merge into the agent
A manifest MAY list default `toolsets`, `skills`, `allowed_tools` and
`max_turns`. An agent's toolsets and skills SHALL be the union of the role's
and its own. An agent's own `allowed_tools` and `max_turns`, when present,
SHALL replace the role's. Role defaults SHALL NOT widen an agent that sets
its own `allowed_tools`.

#### Scenario: Agent keeps its own tool list
- **WHEN** an agent lists `allowed_tools` and its role's manifest lists
  others
- **THEN** its allowed tools are its own, plus its expanded toolsets

#### Scenario: Existing roster unchanged
- **WHEN** the live roster is loaded before and after this change
- **THEN** every agent's expanded allowed tools and skills are identical

### Requirement: Recruiting takes defaults from the role
`recruit.py` SHALL build a new agent's entry from the `developer` manifest's
defaults.

#### Scenario: Recruit a repo
- **WHEN** a repo is recruited
- **THEN** its entry has the `developer` role and that manifest's
  `allowed_tools` and `max_turns`

### Requirement: Service bindings are separate from roles
`instance.json` SHALL bind services (gate, swarm) under `services`, never
under `roles`. A binding's key SHALL be a catalog role, and its agent SHALL
exist in the roster with that role.

#### Scenario: Binding to the wrong role
- **WHEN** `services.gate.agent` names an agent whose role is `docs`
- **THEN** loading fails naming the binding

#### Scenario: Old key
- **WHEN** `instance.json` still has a `roles` key and no `services`
- **THEN** loading fails saying the key was renamed

### Requirement: Doctor checks role text is imported
For a role that ships `role.md`, doctor SHALL report an agent of that role
whose home repo's `CLAUDE.md` does not import it, with the fix line.

#### Scenario: Import missing
- **WHEN** the admin repo's `CLAUDE.md` has no import of the admin
  `role.md`
- **THEN** doctor reports it red for that agent

### Requirement: A role that needs its own script ships in a pack
A role whose work depends on a script that only that role uses SHALL ship
in a pack together with the script, and SHALL name it in its manifest's
default `allowed_tools` with the `{pack}` placeholder. Its agents SHALL
NOT have to repeat those tools in the roster. Its text SHALL name no
operator, company, host or device.

#### Scenario: Fleet role from its pack
- **WHEN** the roster has an agent with role `fleet`, no `allowed_tools`
  of its own, and the fleet pack is listed
- **THEN** the agent's allowed tools are the manifest's defaults, with the
  pack's diagnostics script given as an absolute path

#### Scenario: Pack not listed
- **WHEN** the roster has an agent with role `fleet` and no listed source
  offers that role
- **THEN** loading fails naming the agent and listing the valid roles

### Requirement: Doctor accepts a repo's own role text imported in place
For a role an agent repo carries (`role_md`), doctor SHALL accept an
import of that file relative to the repo (`@ROLE.md`) as well as by full
path, and its fix line SHALL name the relative form.

#### Scenario: Standalone import
- **WHEN** the admin repo's `CLAUDE.md` has the line `@ROLE.md` and its
  manifest's `role_md` is `ROLE.md`
- **THEN** doctor reports no missing role text for the admin
