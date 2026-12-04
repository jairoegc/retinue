# session-context Specification

## Purpose
What rules an OpenCode session gets and which providers may run it: layers by
location, labelled by data class, checked against the roster's approvals.

## Requirements

### Requirement: A session's rules are assembled from layers by location
The engine SHALL assemble the rules of an OpenCode session from, in order: the
operator layer, then for each folder from the session's org folder down to the
session's own folder the `AGENTS.md` of that folder or, when absent, its
`CLAUDE.md`, each flattened with its `@` imports. Files SHALL be read in place
and never copied.

#### Scenario: Folder chain
- **WHEN** a session runs in a repo under an org folder that has its own `CLAUDE.md`
- **THEN** the rules hold the org folder's text, then the repo's, outer to inner

#### Scenario: AGENTS.md preferred
- **WHEN** a folder holds both a hand-written `AGENTS.md` and `CLAUDE.md`
- **THEN** only `AGENTS.md` contributes

#### Scenario: Generated mirror defers to its source
- **WHEN** a folder's `AGENTS.md` begins with the generated-mirror marker and a `CLAUDE.md` exists
- **THEN** the flattened `CLAUDE.md` contributes instead, so a stale mirror is never used

### Requirement: The operator layer needs a personal approval
The operator layer SHALL be included only when the session's provider is
approved for the `personal` class in the session's org. The instance SHALL list
its files, with a global default that an org may override.

#### Scenario: Provider approved for personal
- **WHEN** the provider is approved for `personal` in the org
- **THEN** the rules start with the operator layer

#### Scenario: Provider not approved for personal
- **WHEN** the provider is approved for `internal` but not `personal` in the org
- **THEN** the rules hold no operator layer

### Requirement: A session runs only on an approved provider
A session SHALL run only when its provider is approved in its org for every
class the session needs: `internal` (or `public` for an org marked public), plus
`personal` when the operator layer is included. A session that needs only
`public` SHALL need no approval. A session in no known org SHALL run only on a
provider approved for every class. A refused session SHALL stop before the
model is called and SHALL name the provider, the org and the missing class.

#### Scenario: Unapproved provider
- **WHEN** a session in an org runs on a provider with no approval for it
- **THEN** it is refused before any model call, naming provider, org and class

#### Scenario: Public org
- **WHEN** a session runs in an org marked public on a provider with no approval for it
- **THEN** it runs, and the rules hold no operator layer because there is no personal approval

#### Scenario: Unknown org
- **WHEN** a session's folder is under no org folder
- **THEN** only the subscription, approved for every class, may run it

### Requirement: Assembly failures refuse the session
If a layer cannot be read or flattened (missing file, cycle, depth), the
session SHALL be refused with the reason, and no partial rules SHALL be used.

#### Scenario: Missing operator file
- **WHEN** a listed operator file does not exist
- **THEN** the session is refused naming the file
