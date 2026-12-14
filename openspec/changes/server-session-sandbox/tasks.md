# Tasks

## 1. Spike

- [ ] 1.1 In a scratch server, prove the plugin hook can rewrite a shell command to its bwrap form: the output, the exit code and the card text all stay right
- [ ] 1.2 Measure the per-command start cost and check that TTY and long-running commands behave
- [ ] 1.3 Record the result in the change's design; stop here if the hook can't do it

## 2. Plan and wrapping

- [ ] 2.1 `bin/sandbox.py`: a session plan from the agent, folder and grants (pure, unit-tested)
- [ ] 2.2 Resolve the plan inputs per session id from `spawned.json` or the dev task record; when there is no record, fall back to the narrowest plan
- [ ] 2.3 Plugin: wrap every shell command when the switch is on; fail closed when the plan can't be built
- [ ] 2.4 Approved commands: lift the credential hides only for a command whose approval marker matches

## 3. Checks and rollout

- [ ] 3.1 Doctor: switch off is green with a note; on but unusable is red; on and usable is green
- [ ] 3.2 Canary: a scripted push from a scratch server session lands nothing
- [ ] 3.3 Run the 11 spike evasions through a server session, with an unsandboxed control
- [ ] 3.4 Replay a real dev task (edit, test, commit, approved push) with the switch on in scratch
- [ ] 3.5 `instance.example` and the agent-runs spec; the operator turns the switch on
