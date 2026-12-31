## REMOVED Requirements

### Requirement: Adopt restarts only on request
**Reason**: There is no server unit, so `--restart-server` is gone.
**Migration**: `--restart` restarts the units a product names.

### Requirement: Every OpenCode entry point uses the one resolution
**Reason**: There is no server and no unit installer to resolve a binary for.
**Migration**: The remaining entry points keep the one resolution.

## ADDED Requirements

### Requirement: Adopt restarts a unit only on request
Adopt SHALL restart units only with `--restart`. Without it, adopt SHALL print
which units to restart.

#### Scenario: Nothing restarts unasked
- **WHEN** a product with a long-running unit is adopted without `--restart`
- **THEN** adopt names the unit and restarts nothing

### Requirement: Every entry point resolves OpenCode the same way
Delegation, opening a session and the front-end's wrapper SHALL all use the
engine's single resolution of the OpenCode binary. An explicit `--opencode-bin`
argument, where an entry point has one, SHALL take precedence. When nothing
resolves, the entry point SHALL refuse naming both `opencode.bin` in
`instance.json` and PATH.

#### Scenario: Nothing resolves
- **WHEN** `opencode.bin` is unset and `opencode` is not on PATH
- **THEN** the entry point exits non-zero naming `opencode.bin` in
  `instance.json` and PATH as the two ways to fix it
