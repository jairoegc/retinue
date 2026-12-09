# Tasks

## 1. Mount plan

- [ ] 1.1 Write `bin/sandbox.py` with a pure `sandbox_argv(spec, account, state_dir, hidden)` returning the bwrap prefix; verify with unit tests for bind order, hides after binds, and skipped missing paths.
- [ ] 1.2 Build the hidden list from the gate policy's front-end stores plus the engine's fixed list (secrets store, `~/.ssh`, git credential files, `~/.config/gh`, other accounts); verify the two lists cannot drift with a test.
- [ ] 1.3 Add the availability probe with a per-process cache; verify missing bwrap and a failing probe both return None.

## 2. Wire into headless runs

- [ ] 2.1 Wrap the argv in `headless_opencode._run` when the switch is on; set `GIT_TERMINAL_PROMPT=0` and `GIT_ASKPASS=/bin/false`; verify with a fake bwrap that the argv and env are exact.
- [ ] 2.2 Return `sandbox-unavailable` before the model is called; verify the model process is never started.
- [ ] 2.3 Run the gate canary through the same wrapper; verify a hidden policy file makes the canary fail.
- [ ] 2.4 Add `services.sandbox.headless` to `instance.example` and the schema; grep every reader of the instance schema (engine, swarm, agent repos).

## 3. Proof and rollout

- [ ] 3.1 Integration test (skipped without bwrap): the 11 push evasions from the spike against a local bare remote land 0 pushes; a commit in the working folder succeeds.
- [ ] 3.1b Prove each provider runs sandboxed: claude-agent (its org login bound writable), deepseek, github-copilot, local; one short prompt each in a scratch account.
- [ ] 3.2 Doctor check: sandbox on or off, bwrap version, probe result.
- [ ] 3.3 Replay one delegation per agent and the admin `lista-aseo` routine with the switch on in a scratch instance; list any write that breaks.
- [ ] 3.4 Turn the switch on in the operator's instance after 3.3 is clean (operator decision).
