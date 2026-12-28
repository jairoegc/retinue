# opencode-version Specification

## Purpose
Which OpenCode behaviour the engine relies on at its pinned version, so that a
new version cannot open a path around the gate unnoticed.

## Requirements

### Requirement: Built-in automations are off
Every OpenCode config the engine writes SHALL set `automations` to false, so
nothing runs on a timer outside the gate's tool hooks.

#### Scenario: Server and headless configs
- **WHEN** the engine writes the config of the server or of a headless run
- **THEN** the config sets `automations` to false

### Requirement: A version is pinned only after its canaries pass
A new OpenCode version SHALL be installed beside the pinned one and pinned
only after the gate, queue, delegation and server API canaries pass on it.

#### Scenario: A canary fails
- **WHEN** any of those canaries fails on the new version
- **THEN** the pin stays on the previous version
