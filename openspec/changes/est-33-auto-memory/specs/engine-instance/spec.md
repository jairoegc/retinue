## MODIFIED Requirements

### Requirement: The engine generates the gate policy
The engine SHALL generate the gate's policy from the roster, the grants,
the state-file owners, the engine's own gated scripts (today hard-coded
in the external-write guard), agent manifests' gated scripts, scoped CLIs, the
delegated-run marker and the display names, and SHALL regenerate it after
every change to those inputs. Generation SHALL be atomic. When an input
cannot be read, the previous policy SHALL stay in force and doctor SHALL
report the failure.

#### Scenario: Roster change
- **WHEN** the operator recruits an agent repo
- **THEN** the policy lists its folder before its first session

#### Scenario: Engine scripts stay gated
- **WHEN** the policy is generated and an agent runs `bin/grant.py add`
- **THEN** the call is asked for, as before the move, and
  `bin/grant.py list` passes

#### Scenario: Broken manifest
- **WHEN** a recruited repo's `agent.json` stops parsing
- **THEN** the next policy written gates that repo's scripts from the
  roster's frozen copy of its manifest, or, with no copy, marks the folder
  unreadable so every script call into it is gated; doctor names the
  manifest
