# Proposal

Status: proposed for the future, not scheduled (operator, 2026-12-14).
Depends on `est-8-provider-key-broker` (same socket bridge).

## Why

A sandboxed run shares the host's network (`headless-run-sandbox`, D3).
Pushes fail for lack of credentials, but anything the run can read (repo
content, documents in a granted folder, a company's Jira text fetched with
twg) can still go out through `curl` to any host. Credentials are hidden,
but the data isn't, and for company content that matters as much.

## What Changes

- A sandboxed headless run gets its own network namespace with no route
  out. Its only ways out are Unix sockets bound in from the host:
  - the provider broker (`est-8-provider-key-broker`);
  - an egress proxy, set as `HTTPS_PROXY` and `HTTP_PROXY`, that allows
    `CONNECT` only to the hosts on the run's allow list.
- Each run's allow list is built from:
  - the hosts its toolsets declare (for example, twg declares the
    Atlassian hosts, `uv` declares the package index);
  - the hosts its MCP servers declare;
  - an optional `egress` list per agent in the roster, for exceptions.
- Two modes, set by an instance switch `services.gate.egress`:
  - `report`: everything is allowed, and each host is logged per run;
  - `enforce`: hosts outside the list are refused.
  Start in `report`, build the lists from real logs, then the operator
  flips it.
- A refused connection names the host and the agent, so the operator can
  add it to the roster.

## Capabilities

### New Capabilities

### Modified Capabilities
- `agent-runs`: a sandboxed run reaches only the hosts its agent is allowed.
- `toolsets`: a toolset may declare the hosts it needs.

## Impact

- `bin/sandbox.py`: `--unshare-net`, plus an in-sandbox forwarder from a
  loopback port to the proxy socket, because most tools speak TCP to a
  proxy.
- New `bin/egress_proxy.py`, or an extension of the broker: a CONNECT proxy
  with per-run allow lists and a log under the state folder.
- Roster schema: toolset `hosts`, agent `egress`. Grep every reader of the
  roster before calling this done.
- MCP servers that a headless run starts inside the sandbox need their
  hosts declared, or they break in `enforce` mode.
- Server sessions are out of scope until `est-11-session-org-sandbox` lands.
