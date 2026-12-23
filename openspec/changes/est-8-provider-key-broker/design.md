# Design

## Context

Each delegation account (`<provider>-<org>`) has its own login store, which
`oc_auth.py` fills from the operator's terminal. The sandbox binds the run's
account folder writable, so the run can read `auth.json`. Provider requests
are plain HTTPS with a bearer or API-key header for API-key providers.
Copilot first exchanges a GitHub OAuth token for a short-lived Copilot
token. claude-agent goes through the Claude CLI and its own config
folder.

## Goals / Non-Goals

**Goals:**
- No sandboxed run can read a long-lived provider credential, for every
  provider the broker serves.
- No change to how the operator logs in.

**Non-Goals:**
- Server sessions (the server process holds its own keys, out of the
  sandbox's reach; see `est-11-session-org-sandbox`).
- Rate limiting or spend control in the broker (the ledger stays the
  source).

## Decisions

### D1. Host-side proxy on a Unix socket
The broker listens on `$XDG_RUNTIME_DIR/retinue/broker.sock`, which is
bound into the sandbox. A Unix socket works even after the sandbox loses
the network (`est-10-run-network-egress`), and only processes that can reach the
socket can use it. Alternative: a loopback TCP port. Every process on the
host can reach that, and it stops working once the network namespace is
unshared.

### D2. Per-run token, not per-provider
When `run_opencode` starts a run, it asks the broker for a run token bound
to (provider, org, run id), and the token expires when the run exits. The
run's config carries only that token. A leaked token is useless outside
its run, and it reaches only that provider's API host.

### D3. Requests forward only to the provider's host
The broker forwards to the provider's configured base URL alone, whatever
the request asks for. It isn't a general proxy.

### D4. Provider by provider
| Provider | Path | Gate before switching |
|---|---|---|
| local | no key, unchanged | none |
| DeepSeek and other API-key providers | header injection | a scratch run answers |
| github-copilot | the broker holds the OAuth token, does the exchange and injects the short-lived token | spike: OpenCode accepts a custom base URL for Copilot |
| claude-agent | spike: can the CLI's OAuth be brokered, or does its config folder have to stay | spike decides; otherwise documented as an exception |

## Risks / Trade-offs

- [The broker is a new long-lived process holding every key] → it runs
  outside every sandbox, as the operator's user, the same trust as the
  server; it logs no request bodies.
- [Provider APIs with streaming or websockets] → stream the response
  through as-is; test with each provider's streaming mode.
- [The OpenCode provider config may not allow a base URL override for every
  provider] → found in the spike; that provider stays unbrokered and the
  doctor says so.
