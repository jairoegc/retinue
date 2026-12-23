# Design

## Context

bubblewrap's `--unshare-net` leaves only a loopback interface inside the
sandbox. Bound Unix sockets still work, so the broker socket from
`est-8-provider-key-broker` survives. Tools reach the outside through
`HTTPS_PROXY` (curl, git, uv, Node and Python HTTP clients mostly honour
it), and `run_env.opencode_env` already controls the environment exactly.

## Goals / Non-Goals

**Goals:**
- A sandboxed run can't send data to a host its agent isn't allowed.
- Ship the allow lists from evidence (report mode), not by guessing.

**Non-Goals:**
- TLS inspection or content filtering. The proxy sees host names only.
- DNS exfiltration through the host's resolver: with no network there is
  no resolver inside, and names resolve at the proxy.
- Server sessions.

## Decisions

### D1. No network, plus a proxy, rather than firewall rules
`--unshare-net` plus a proxy needs no root, and it's the same for every run.
Alternatives: nftables per cgroup needs root and is host-specific;
slirp4netns or pasta give a full network that still needs filtering.

### D2. In-sandbox forwarder
A tiny forwarder (Python, started by the wrapper before OpenCode) listens on
`127.0.0.1:<port>` inside the sandbox and relays to the proxy socket.
`HTTPS_PROXY=http://127.0.0.1:<port>`. A tool that ignores proxy settings
simply can't connect, and that fails closed.

### D3. Allow lists come from declarations
Hosts are declared where the need is: a toolset (`twg`: the Atlassian
hosts; `uv run`: the package index), an MCP server entry, or an agent's
`egress` exception. The run's list is their union, computed by
`delegate.py` and passed to the proxy with the run token.

### D4. Report first
In `report` mode the proxy allows every host and appends
`{run, agent, host}` to `egress.jsonl`. The doctor summarizes the hosts per
agent that aren't declared yet, which is the to-do before `enforce`.

## Risks / Trade-offs

- [Tools that ignore the proxy variables break in enforce] → the report
  phase can't see them (they fail), so run the replay set in enforce in
  scratch before the switch.
- [A broad allowed host (a SaaS API) is still a way out] → accepted. The
  aim is to stop arbitrary hosts, not to inspect permitted APIs.
- [Package installs at run time] → the package index is declared by the
  toolset that needs it, nowhere else.
