## ADDED Requirements

### Requirement: A retired engine skill does not refuse the instance
A skill the engine no longer ships, still listed by a roster agent and offered
by no source, SHALL be left out of that agent's skills, and the instance SHALL
load. Any other unknown skill SHALL still refuse the instance.

#### Scenario: A roster that still lists learn
- **WHEN** an agent lists `learn` and no source offers it
- **THEN** the instance loads without it, the doctor reports the dangling
  link, and linking removes it

## MODIFIED Requirements

### Requirement: A skill link is judged by its own target text
Linking and the doctor SHALL compare a link by its own target text, so a
link to a version folder or a checkout counts as pointing elsewhere. Links
into the running engine's `skills/` SHALL remain a known source, so links
made before adoption are replaced, not left behind.

#### Scenario: First adoption
- **WHEN** the engine is adopted and an agent's link to an engine skill points
  into the engine checkout
- **THEN** the doctor reports it as pointing elsewhere, and linking
  replaces it with a link to `<opt>/engine/current/skills/<name>`

#### Scenario: Link pinned to a version folder
- **WHEN** a link points at `<opt>/engine/0.2.0/skills/<name>` while
  `current` is 0.2.0
- **THEN** the doctor still reports it as pointing elsewhere, because it
  would go stale on the next adoption
