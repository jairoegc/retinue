# Tasks

## 1. Mount plan

- [x] 1.1 Write `bin/sandbox.py` with a pure `sandbox_argv(spec, account, state_dir, hidden)` returning the bwrap prefix; verify with unit tests for bind order, hides after binds, and skipped missing paths.
- [x] 1.2 Build the hidden list from the gate policy's front-end stores plus the engine's fixed list (secrets store, `~/.ssh`, git credential files, `~/.config/gh`, other accounts); verify the two lists cannot drift with a test.
- [x] 1.3 Add the availability probe with a per-process cache; verify missing bwrap and a failing probe both return None.

## 2. Wire into headless runs

- [x] 2.1 Wrap the argv in `headless_opencode._run` when the switch is on; set `GIT_TERMINAL_PROMPT=0` and `GIT_ASKPASS=/bin/false`; verify with a fake bwrap that the argv and env are exact.
- [x] 2.2 Return `sandbox-unavailable` before the model is called; verify the model process is never started.
- [x] 2.3 Run the gate canary through the same wrapper; verify the canary receives the run's bwrap prefix with its own world folder writable.
- [x] 2.3b Verify live (OpenCode 2.2.7, canary world only, no probe record) that hiding the gate's code makes the sandboxed canary report not live; hiding only the policy file keeps it live because the guards fail closed (2026-12-09).
- [x] 2.4 Add `services.gate.headless_sandbox` to `instance.example` and the schema; grep every reader of the instance schema (engine, swarm, agent repos).

## 3. Proof and rollout

- [x] 3.1 Integration test (skipped without bwrap): an `eval` push against a local bare remote lands nothing; a write in the working folder succeeds.
- [x] 3.1c Extend 3.1 to all 11 spike evasions and a commit in the working folder.
- [x] 3.1b Prove each provider runs sandboxed: claude-agent (its org login bound writable), deepseek, github-copilot, local; one short prompt each in a scratch account.
  - 2026-12-14: github-copilot, after the operator's copilot login for the work org, reached and authenticated from inside the sandbox; GitHub answered "exceeded your monthly quota" (seat quota, not the sandbox).
  - 2026-12-09, forced on in memory: claude-agent/haiku, deepseek/deepseek-flash and local/gpt-oss-20b answered from inside the sandbox (canary inside too). github-copilot fails with and without the sandbox: the work org's copilot account has no login yet (`oc_auth.py --account copilot --org <org>`, operator).
- [x] 3.2 Doctor check: sandbox on or off, bwrap version, probe result.
- [x] 3.3 Replay one delegation per agent and each scheduled routine with the switch on in a scratch instance; list any write that breaks.
  - 2026-12-14, forced on in memory, then live: a granted write and read on a Windows-mounted shared folder, a mailbox post, `uv run` with openpyxl (admin) and a twg Jira read (the work org's context agent) all work; dev agents have no shell in delegations, so their shell steps are refused the same with the sandbox on or off. The scheduled routine's first sandboxed run is its next calendar run.
- [x] 3.4 Turn the switch on in the operator's instance after 3.3 is clean (operator decision).
  - 2026-12-14, operator: on in the instance; the gate policy regenerated in the same script.
