## MODIFIED Requirements

### Requirement: Unknown roles are refused
The instance loader SHALL refuse a roster agent whose `role` is not in the
catalog. The error SHALL name the agent and list the valid roles. Inside a
session's box, an agent with an unknown role whose repo is not there SHALL be
left out instead, with every agent sharing that role: a repo can carry its own
role, and the box hides it.

#### Scenario: Typo in a roster role
- **WHEN** an agent has role `devloper`
- **THEN** loading fails naming that agent and listing valid roles

#### Scenario: A hidden repo carries the role
- **WHEN** the instance loads inside a box and another org's agent has a role
  only its own repo defines
- **THEN** it loads without that agent
