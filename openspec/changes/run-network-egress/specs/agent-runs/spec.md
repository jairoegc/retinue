## ADDED Requirements

### Requirement: A sandboxed run reaches only its allowed hosts
When the egress switch is `enforce`, a sandboxed headless run SHALL have no
direct network access. Its connections SHALL go through the egress proxy,
which SHALL allow only the hosts its toolsets, its MCP servers and its
roster `egress` entry declare, plus the provider broker.

#### Scenario: Undeclared host
- **WHEN** a sandboxed run executes `curl https://example.org` and example.org is not on its list
- **THEN** the connection is refused and the refusal names the host and the agent

#### Scenario: Declared host
- **WHEN** a context agent with the twg toolset reads a Jira item
- **THEN** the read succeeds

#### Scenario: Tool that ignores the proxy
- **WHEN** a sandboxed run opens a direct TCP connection to any outside address
- **THEN** the connection fails

### Requirement: Report mode logs hosts without refusing
When the egress switch is `report`, every connection SHALL be allowed and the
host SHALL be recorded with the run and the agent. The doctor SHALL list the
undeclared hosts for each agent.

#### Scenario: Building the list
- **WHEN** an admin run fetches from the package index in report mode
- **THEN** the host is logged for admin@agents and the doctor shows it as undeclared until a toolset declares it
