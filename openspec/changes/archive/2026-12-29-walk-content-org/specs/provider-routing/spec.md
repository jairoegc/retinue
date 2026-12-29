## ADDED Requirements

### Requirement: The caller's org has a say in the provider
When a run or a session is started from a folder of one org for an agent of
another, a provider SHALL serve it only if both orgs allow it: it is in the
caller's org list too, it is not Copilot, and for the subscription both orgs
use the same Claude login. A target in the orchestrator's org is exempt from
the login rule. When none qualifies it SHALL be refused with the reason. A call
from the orchestrator's org, or from no org, SHALL NOT be restricted.

#### Scenario: Corporate text to a personal agent
- **WHEN** a session in a corporate org delegates to a personal agent
- **THEN** it may run on the local model and never on DeepSeek, the free
  gateway or the personal Claude login

#### Scenario: A review by the hub
- **WHEN** a corporate session delegates to the gate, in the orchestrator's org
- **THEN** it may run on the subscription

#### Scenario: The orchestrator delegates
- **WHEN** the orchestrator delegates to an agent of any org
- **THEN** the target's own org list decides, as before
