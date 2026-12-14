## MODIFIED Requirements

### Requirement: The passive check covers the OpenCode server
The doctor SHALL report one `opencode` area that fails on: the unit missing,
disabled or inactive; a health task whose last record says the server did not
answer; an enabled `claude-rc-*` unit; and a Tailscale address that no longer
matches the one in the unit. It SHALL NOT read the account folder, the password
or call the authenticated API.

#### Scenario: Server down
- **WHEN** the unit is inactive
- **THEN** the area is red and names `systemctl --user status retinue-opencode`

#### Scenario: Session missing
- **WHEN** the server answers and no orchestrator session is open
- **THEN** the area stays green

#### Scenario: Health record failed
- **WHEN** the health task's last record says the server did not answer
- **THEN** the area is amber and names the server unit's log

#### Scenario: Stale address
- **WHEN** the Tailscale IPv4 differs from the unit's hostname
- **THEN** the area is red and names `oc_service.py install`

#### Scenario: Password never read
- **WHEN** the check runs
- **THEN** it reads the unit text, the unauthenticated health answer and the
  health task's state file, and never the env file
