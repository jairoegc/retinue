# toolsets Specification

## Purpose
Let an instance give an agent named bundles of tools instead of long tool
lists, with one expansion every engine consumer shares.

## Requirements

### Requirement: Toolsets expand into allowed tools
A roster agent MAY list toolsets by name. The instance loader SHALL expand
them into the agent's allowed tools, merged with any tools listed
directly, without duplicates. Every consumer of an agent's allowed tools
SHALL see the expanded list.

#### Scenario: Toolsets and tools together
- **WHEN** an agent lists toolsets `mail-read` and `office`, and the tool
  `Read`
- **THEN** a delegation to it allows every tool of both bundles plus
  `Read`, each once

### Requirement: The engine defines the standard bundles; an instance may add its own
The engine SHALL define `office`, `mail-read`, `mail-draft`,
`calendar-read`, `web-research` and `docs-search`. An instance MAY define
additional bundles. An instance SHALL NOT redefine an engine bundle under
the same name. An engine bundle SHALL NOT name a tool or script the engine
does not ship.

#### Scenario: Instance redefines an engine bundle
- **WHEN** the instance defines its own `office`
- **THEN** loading the instance fails, and the error names the bundle

#### Scenario: The discarded attachment bundle is gone
- **WHEN** an agent lists `mail-attach`
- **THEN** the instance check names the agent and the unknown toolset, as
  for any other unknown toolset

#### Scenario: Engine path in an instance bundle
- **WHEN** an instance bundle lists `Bash(python3 {engine}/bin/x.py:*)`
- **THEN** the expanded tool names the engine's absolute path in place of
  `{engine}`

### Requirement: Unknown toolsets fail loudly
An agent naming a toolset that no bundle defines SHALL make the instance
check fail, and the doctor SHALL report it. Delegating to that agent SHALL
be refused.

#### Scenario: Typo in a toolset
- **WHEN** an agent lists `mail-raed`
- **THEN** the instance check names the agent and the unknown toolset

### Requirement: Mail toolsets never include sending
No engine bundle SHALL include a tool that sends, replies or forwards
mail.

#### Scenario: Reviewing the mail bundles
- **WHEN** `mail-read` and `mail-draft` are expanded
- **THEN** none of their tools sends, replies or forwards mail

### Requirement: The engine placeholder expands in every tool list
The instance loader SHALL replace `{engine}` with the engine's absolute
path in every tool string an agent ends up with. That covers toolset
bundles, an agent's own `allowed_tools` and a role's default
`allowed_tools`. The expanded value SHALL be the one every consumer of an
agent's allowed tools sees. The roster SHALL NOT need an absolute engine
path to grant an engine script.

#### Scenario: Agent's own tool
- **WHEN** an agent lists `Bash(python3 {engine}/bin/knowledge.py:*)`
- **THEN** its allowed tools hold that tool with the engine's absolute path
  in place of `{engine}`

#### Scenario: Role default
- **WHEN** a role manifest's default `allowed_tools` names `{engine}` and
  the agent sets none of its own
- **THEN** the agent's allowed tools hold the expanded path

#### Scenario: Engine moved
- **WHEN** the engine is checked out at another path and the roster is
  unchanged
- **THEN** the expanded tools name the new path

### Requirement: Pack placeholders expand in every tool list
The instance loader SHALL replace `{pack}` in a pack role's default tools
with that pack's absolute path, and `{pack:<name>}` anywhere (an agent's
own tools, a toolset, any role) with the path of the listed pack of that
name. It SHALL do so where `{engine}` is expanded, so every consumer sees
the expanded list. A bare `{pack}` outside a pack role, or an unlisted
pack name, SHALL make loading fail, naming the agent.

#### Scenario: Pack role default
- **WHEN** the fleet pack's role lists
  `Bash(python3 {pack}/scripts/diagnose.py:*)` and the agent sets no tools
- **THEN** the agent's allowed tools hold the pack's absolute path in
  place of `{pack}`

#### Scenario: Agent's own tool names a pack
- **WHEN** an agent lists `Bash(python3 {pack:fleet}/scripts/diagnose.py:*)`
  and the `fleet` pack is listed
- **THEN** its allowed tools hold the fleet pack's absolute path

#### Scenario: Pack moved
- **WHEN** the pack folder moves and `instance.json` `packs` names the new
  path
- **THEN** the expanded tools name the new path

#### Scenario: Bare placeholder in the roster
- **WHEN** an agent lists `Bash(python3 {pack}/scripts/x.py:*)` in its own
  `allowed_tools`
- **THEN** loading fails, naming the agent, because the roster does not
  say which pack is meant

#### Scenario: Unlisted pack
- **WHEN** an agent's tool names `{pack:invoices}` and no listed pack is
  named `invoices`
- **THEN** loading fails, naming the agent and the pack
