# Spec Delta

## MODIFIED Requirements

### Requirement: Durable state lives in files with one owner
State that must outlive a conversation SHALL be written to files under the
engine's state folder (`~/.local/state/retinue/`), each file with exactly
one writer agent declared in the roster. Configuration the operator edits
SHALL stay in the instance, owned by the operator.

#### Scenario: Non-owner write
- **WHEN** an agent other than the owner tries to write a state file
- **THEN** the write is blocked

#### Scenario: Owner writes in the state folder
- **WHEN** the orchestrator records a delegation session id
- **THEN** it lands in the state folder's `sessions.json`, and the
  instance repo's `git status` shows nothing new
