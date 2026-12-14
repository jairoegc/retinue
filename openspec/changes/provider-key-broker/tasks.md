# Tasks

## 1. Spikes

- [ ] 1.1 Per provider: does the OpenCode provider config accept a base URL and a placeholder key (DeepSeek, Copilot, claude-agent)?
- [ ] 1.2 Copilot: can the broker hold the OAuth token and do the token exchange, with OpenCode pointed at it?
- [ ] 1.3 claude-agent: can its OAuth be brokered, or must its config folder stay readable (then document the exception)?
- [ ] 1.4 Record the results in the design's D4 table

## 2. Broker

- [ ] 2.1 `bin/key_broker.py`: Unix-socket proxy, run tokens per (provider, org, run), forward only to the provider host, stream responses, no body logging
- [ ] 2.2 User service unit in `oc_service.py`, started with the server units
- [ ] 2.3 Unit tests: token expiry, refusal of a different host, missing key

## 3. Runs

- [ ] 3.1 `run_opencode`: get a run token, write the brokered base URL into the run's config, revoke the token on exit
- [ ] 3.2 `bin/sandbox.py`: hide the login store for brokered providers; bind the broker socket
- [ ] 3.3 Fail closed with `broker-unavailable`
- [ ] 3.4 Doctor: broker health, and unbrokered providers in amber

## 4. Proof and rollout

- [ ] 4.1 A sandboxed probe tries to read its provider key, for each brokered provider, with an unbrokered control
- [ ] 4.2 Replay the usual delegations (docs, admin with uv, twg) with the broker on
- [ ] 4.3 Turn on provider by provider; agent-runs spec
