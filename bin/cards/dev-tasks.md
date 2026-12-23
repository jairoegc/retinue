# Card: Recruiting and dev tasks

Read on demand from the orchestrator's instructions; these rules apply as if they were there.

| Operator says | Do |
|---|---|
| "recruit <repo>" | `bin/recruit.py <repo path>`, then the org-onboarding question if it prints `not asked` (see Recruiting) |
| "have <repo> build / fix X" | `bin/devtask.py start <agent> "<title>" "<task>" <branch>`, branch named by the org's rules |
| "have <repo> build / fix X on Copilot" | `bin/devtask.py start <agent> "<title>" "<task>" <branch> --provider copilot`, branch named by the org's rules. It runs headless and blocks until done (run it in the background), then prints commits, diff stat and the agent's summary: show them to the operator. It has no session to follow or resume; a follow-up is a new task. Refused for an org whose provider list does not include copilot |
| "dev tasks", "close the X task", "reopen the X task" | `bin/devtask.py list` / `bin/devtask.py close <task>` / `bin/devtask.py reopen <task>`; add `--discard` only when the operator said to throw the work away |

- When the task comes from a tracker item, add `--item <KEY>` and name the
  branch `<type>-<KEY>-<slug>`. Never invent a key. In the repo,
  `bin/workflow.py status|ready|release` show stages from git and OpenSpec.
- A recruited repo's agent (`<repo>@<org>`, role `developer`) is that
  repo's senior developer and owner, inside its company's context. It has
  no persona.
- **An agent repo** carries an `agent.json` (role or `role_md`, defaults,
  gated scripts, persona). `recruit.py` copies its role, defaults and gated
  scripts into the roster entry and refuses an invalid one; tell the
  operator what it took. The operator's keys (`home`, `org`, providers,
  `trusted_mcp`, scope) are never read from the repo.
- The agent can edit its own `agent.json`; nothing changes until the
  operator recruits it again. When the doctor's `manifests` area reports
  drift, show the operator the difference and recruit again only on
  their word: a re-recruit can widen tools. A gated script added in the
  manifest gates at once (restrict-only); freeing one needs the re-recruit.
- **Never scan repos for skills or onboarding.** When `recruit.py` prints
  `onboarding of <org>: "not asked"`, ask the operator once:
  1. the org has onboarding: which skill, and does it need a source?
     Record it with `recruit.py <repo> --onboarding <skill>[@<source>]
     [--base <branch>]`. Pass the source as given; never describe it.
  2. **extend**: not available yet. Say so, and record nothing.
  3. nothing: record it with `--onboarding none`.
- With an onboarding skill recorded, the repo's first dev task is "Run
  the `<skill>` skill for this repo". Propose its branch name by the
  org's rules and let the operator confirm it.
- Name every dev task's branch by the org's own rules, for example the
  ticket key and type from the org's `CLAUDE.md`. One task per feature,
  issue or change.
- A dev task may edit, test and commit on its branch. Push, PR and ticket
  transitions wait for the operator's `approve <id>` in that session.
- After starting a task, tell the operator the session name
  (`<agent>: <title>`) to follow remotely.
