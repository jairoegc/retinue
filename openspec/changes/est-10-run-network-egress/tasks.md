# Tasks

## 1. Prerequisite and spike

- [ ] 1.1 `est-8-provider-key-broker` shipped (its Unix socket reaches the provider)
- [ ] 1.2 Spike: OpenCode, git, uv, twg and the usual MCP servers inside `--unshare-net` with a proxy forwarder; list which tools honour `HTTPS_PROXY`

## 2. Proxy and sandbox

- [ ] 2.1 Egress proxy: CONNECT on a Unix socket, per-run allow lists, `report` and `enforce`, `egress.jsonl` log
- [ ] 2.2 `bin/sandbox.py`: `--unshare-net`, the in-sandbox forwarder, the proxy variables in `run_env`
- [ ] 2.3 The allow list per run, from toolset `hosts`, MCP server hosts and the roster's agent `egress`
- [ ] 2.4 Roster schema and validation; grep every roster reader (engine, swarm, agent repos)

## 3. Checks and rollout

- [ ] 3.1 Doctor: switch state; in report mode, the undeclared hosts per agent
- [ ] 3.2 Probe: curl to an undeclared host is refused and a raw TCP connection fails, with an unsandboxed control
- [ ] 3.3 Run report mode for two weeks of real runs; declare the hosts the logs show
- [ ] 3.4 Replay the usual delegations in enforce (in scratch); the operator flips the switch
