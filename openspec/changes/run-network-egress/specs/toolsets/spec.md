## ADDED Requirements

### Requirement: A toolset may declare the hosts it needs
A toolset SHALL be able to list the network hosts its tools reach. A run of
an agent with that toolset SHALL have those hosts on its egress allow list.

#### Scenario: twg toolset
- **WHEN** the twg toolset declares the Atlassian hosts and an agent has the toolset
- **THEN** the agent's sandboxed runs may connect to those hosts in enforce mode
