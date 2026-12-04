## ADDED Requirements

### Requirement: A document id names its project
A read or proposal without a project SHALL take the project whose
knowledge roots hold the document. When no root or more than one holds
it, or a search names no project, the request SHALL be refused with the
list of projects. The roster's access check SHALL apply to the inferred
project as to a named one.

#### Scenario: Reading a search hit
- **WHEN** a session reads a document id returned by search, naming no
  project
- **THEN** the document is read from the project that holds it

#### Scenario: Searching with no project
- **WHEN** a search names no project
- **THEN** it is refused, naming the projects
