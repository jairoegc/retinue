# Proposal

## Why

The provider walk read only the target agent's org, so text written in one
org could reach a provider that org never listed.

## What Changes

- `delegate.py` and `spawn.py` also check the org of the folder they are
  called from, and refuse when no provider serves both.

## Capabilities

### Modified Capabilities
- `provider-routing`: the caller's org has a say.

## Impact

- `bin/provider_policy.py`, `bin/delegate.py`, `bin/spawn.py`.
- Not covered: what the orchestrator sends (it is the operator's routing),
  and swarm runs.
