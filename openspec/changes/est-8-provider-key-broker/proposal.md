# Proposal

Status: proposed for the future, not scheduled (operator, 2026-12-14).

## Why

A sandboxed headless run has to read its account's OpenCode login store,
because that is where its provider key lives (`headless-run-sandbox`, design
D3, "known gap"). A model told to by a poisoned page or file can read
that key and send it anywhere the network reaches. A key that leaks is a
standing credential, worse than one bad push.

## What Changes

- A credential broker on the host holds the provider keys. A sandboxed run
  never sees them:
  - the run's account login store is hidden inside the sandbox, or holds
    only a placeholder key;
  - the run's OpenCode config points the provider's base URL at the broker,
    reached over a Unix socket bound into the sandbox;
  - the broker adds the real credential and forwards the request only to
    that provider's own API host.
- The broker reads keys from the same login stores `oc_auth.py` writes, so
  the operator's login flow doesn't change.
- API-key providers come first (DeepSeek and the like). The local model
  needs no key. GitHub Copilot (an OAuth token exchange) and claude-agent
  (its org's `CLAUDE_CONFIG_DIR`, with token refresh) are spiked one at a
  time. Each provider stays on the current path until its spike passes.
- A provider the broker can't serve keeps today's behaviour, and the
  doctor names it as "key readable by runs".
- Fail closed: when the broker is down, a brokered run fails with
  `broker-unavailable`, and the key store is never mounted as a fallback.

## Capabilities

### New Capabilities

### Modified Capabilities
- `agent-runs`: a sandboxed run reaches its provider without reading the
  provider's credential.

## Impact

- New `bin/key_broker.py`: a small HTTP proxy on a Unix socket, run as a
  user service next to the OpenCode server units in `oc_service.py`.
- `bin/sandbox.py`: hide the login store and bind the broker socket.
- `bin/oc_org_config.py`, `opencode_providers.py`: a base URL per brokered
  provider in the run's config.
- `bin/doctor.py`: the broker's health, and providers left unbrokered.
- Foundation for `est-10-run-network-egress`, which uses the same socket bridge.
