# Tasks

## 1. Spike (scratch server, fake secrets; stop if one fails)

- [x] 1.1 The plugin records a session before its first command, child sessions included
- [x] 1.2 `session.move`, symlinks, nested subagents, background and timed-out commands stay in the first org
- [x] 1.3 The real Claude login and a real reply work inside the outer box
- [x] 1.4 Cost of listing secret files in the largest repo, per command
- [x] 1.5 Record the results in the design

## 2. Boxes (tests first)

- [x] 2.1 `bin/sandbox.py`: a session plan from folder, org, grants and worktree (pure)
- [x] 2.2 The shell wrapper: read the record, build the box, refuse when it cannot
- [x] 2.3 The outer box in the wrapper that starts OpenCode
- [x] 2.4 Plugin: session record and the path check for file tools
- [x] 2.5 Gate: one-use record when a card releases a shell command; the wrapper consumes it

## 3. Rollout

- [x] 3.1 Doctor and canary: one boxed command that must fail and one that must work
- [x] 3.2 Run the earlier spike's evasions through a session, with an unboxed control
- [x] 3.3 Replay a real dev task: edit, test, commit, approved push
- [ ] 3.4 Operator turns on `jairoegc`; once real use shows no false refusal, the work org, then the rest
