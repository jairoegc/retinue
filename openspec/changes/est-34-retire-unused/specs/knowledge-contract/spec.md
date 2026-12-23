## REMOVED Requirements

### Requirement: A proposal is a draft, never an edit
**Reason**: No proposal was ever made.
**Migration**: A document changes by a branch and a pull request in its own repo.

## ADDED Requirements

### Requirement: The knowledge tool only reads
The knowledge tool SHALL offer search, read and the list of projects, and
SHALL offer no way to write or propose a document.

#### Scenario: An old call
- **WHEN** an agent calls the tool with the action `propose`
- **THEN** it is refused, and the reason says to use a branch in the document's repo
