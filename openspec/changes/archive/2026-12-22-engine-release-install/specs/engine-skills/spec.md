# Spec Delta

## ADDED Requirements

### Requirement: Engine skill links go through the adopted install
When the instance's `release.json` adopts an engine, linking SHALL point
an engine skill's link at `<opt>/engine/current/skills/<name>`, written
unresolved, so adopting or rolling back moves every link at once. With no
engine adopted, or when `current` is missing, links SHALL point at the
running engine's `skills/`.

#### Scenario: A later adoption
- **WHEN** `current` flips from one engine version to the next
- **THEN** no link changes and each one reaches the new version's skill

#### Scenario: Broken current
- **WHEN** `release.json` adopts an engine but `current` points at nothing
- **THEN** linking falls back to the running engine's `skills/`, and the
  doctor's release check is red

### Requirement: A skill link is judged by its own target text
Linking and the doctor SHALL compare a link by its own target text, so a
link to a version folder or a checkout counts as pointing elsewhere. Links
into the running engine's `skills/` SHALL remain a known source, so links
made before adoption are replaced, not left behind.

#### Scenario: First adoption
- **WHEN** the engine is adopted and an agent's `learn` link points into
  the engine checkout
- **THEN** the doctor reports it as pointing elsewhere, and linking
  replaces it with a link to `<opt>/engine/current/skills/learn`

#### Scenario: Link pinned to a version folder
- **WHEN** a link points at `<opt>/engine/0.2.0/skills/learn` while
  `current` is 0.2.0
- **THEN** the doctor still reports it as pointing elsewhere, because it
  would go stale on the next adoption
