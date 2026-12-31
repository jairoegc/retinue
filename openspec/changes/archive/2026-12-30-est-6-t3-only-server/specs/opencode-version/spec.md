## MODIFIED Requirements

### Requirement: A version is pinned only after its canaries pass
A new OpenCode version SHALL be installed beside the pinned one and pinned
only after the gate, queue and delegation canaries pass on it.

#### Scenario: A canary fails
- **WHEN** any of those canaries fails on the new version
- **THEN** the pin stays on the previous version
