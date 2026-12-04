# engine-skills Specification

## Purpose
Deliver skills that live in the engine to the agents that need them,
without copying them into each agent repo.

## Requirements

### Requirement: Roster agents list their engine skills
A roster agent MAY list skills by name. Each name SHALL resolve, in the
order instance (`skills/<name>/`), the agent's own repo
(`skills/<name>/`), engine. An instance skill SHALL win over the agent's
own; the agent's own SHALL win over the engine's without an override, and
SHALL resolve for that agent only. A name the instance and the engine
both offer SHALL need an `overrides` entry. An unknown name SHALL make the
instance check fail.

#### Scenario: Typo in a skill name
- **WHEN** the admin lists `expense`
- **THEN** the instance check names the agent and the unknown skill

#### Scenario: Skill from the agent's own repo
- **WHEN** the admin lists `expenses`, its own repo has
  `skills/expenses/` and neither the instance nor the engine offers it
- **THEN** the instance check passes and the skill's source is the admin
  repo

#### Scenario: Instance skill of the same name
- **WHEN** the instance has `skills/expenses/` and the admin repo too
- **THEN** the instance's copy is the source for the admin

#### Scenario: Another agent lists it
- **WHEN** an agent whose repo has no `skills/expenses/` lists `expenses`
- **THEN** the instance check names that agent and the unknown skill

#### Scenario: Skill from a pack
- **WHEN** `instance.json` still lists `packs`
- **THEN** loading fails, saying packs are retired and that the skill
  belongs in the agent repo's `skills/`

### Requirement: Engine skills are linked, never copied
Linking SHALL create, in the agent repo's `.claude/skills/`, a symbolic
link to the folder the lookup chose for that skill, the agent's own
`skills/<name>/` included, and SHALL exclude it from the agent repo's git
through the local exclude file. Linking SHALL be idempotent. It SHALL
refuse to replace a real folder of the same name. Links into a source it
knows (the instance's `skills/`, the engine's `skills/`, the agent's own
`skills/`) that the agent no longer needs SHALL be removed; other links
SHALL be left alone, and the doctor SHALL report each link no listed
skill wants.

#### Scenario: Agent repo has its own folder with that name
- **WHEN** `.claude/skills/expenses` already exists as a real folder
- **THEN** linking stops for that agent and names the folder, and leaves
  it untouched

#### Scenario: Re-run
- **WHEN** linking runs twice
- **THEN** the second run changes nothing

#### Scenario: Skill moved from a pack to the agent's repo
- **WHEN** the admin's `expenses` link points into `retinue-packs` and the
  admin repo now has `skills/expenses/`
- **THEN** linking replaces the link with one to the repo's own folder

#### Scenario: Skill moved from the engine to a pack
- **WHEN** `instance.json` lists `packs` to move a skill out of the engine
- **THEN** loading fails, saying packs are retired, and no link moves

#### Scenario: Pack dropped from the instance
- **WHEN** an agent still has a link into a retired pack folder that no
  listed skill wants
- **THEN** linking leaves it, since packs are no longer a known source,
  and the doctor's skills area reports it with the command to remove it

### Requirement: The doctor checks the links
The doctor SHALL report a skill listed in the roster whose link is
missing, broken or pointing anywhere but the source the lookup chose, with
the linking command as a fix marked safe.

#### Scenario: Engine moved
- **WHEN** the engine folder moves and the link breaks
- **THEN** the doctor reports it, with the linking command as a safe fix

#### Scenario: Link still on the engine copy
- **WHEN** the lookup chooses a pack's `expenses` and the agent's link
  points at the engine's
- **THEN** the doctor reports it as pointing elsewhere, with the linking
  command as a safe fix
