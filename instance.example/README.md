# Example instance

A working instance with neutral names, used by the engine's tests. Copy it
to a private repo of your own (see the engine README, "Set up an
instance") and change what follows. JSON has no comments, so this file
says what each part is for.

## Personalise first

| File | Change |
|---|---|
| `instance.json` | `operator` (your name, time zone); `orgs` (one per company or area, `ip: "private"` unless you mean to publish); `repo_root` (the folder your repos live under); `orchestrator` (its id and display name); `cast` (a folder of `retinue-casts`; `office` is plain job titles); `opencode.bin` if OpenCode isn't on PATH |
| `roster.json` | one entry per agent: `role`, `home` (its repo), `org`, tools or `toolsets`, `max_turns`; `harness: "opencode"` with `providers` for an agent on OpenCode |
| `roster.json` `org_providers` | per org, the providers allowed to see its data, in the order tasks try them |
| `roster.json` `providers` | per provider, the models for each tier (`smart`, `standard`, `fast`) |
| `deny-list.txt` | every name that must never enter the engine: your user name, companies, private repos, `re:` patterns; `cast:` entries for persona names |
| `brief.json` | only if you schedule the brief: its calendar and which agent reads which source |
| `prompts/` | the text the engine sends; edit the words, keep the `$fields` |

## Leave as they are until you need them

- `services`: which roster agents act as the gate and the swarm.
  `services.gate.approval_cards` (default `false`) lets an interactive session
  show a gated call as an Approve / Decline card in T3 Code or the OpenCode
  web UI, besides typed `approve <id>`. It takes effect only while the
  front-end fence holds (the doctor's gate area says so), at the next
  OpenCode's start. `services.gate.headless_sandbox` (default `false`) starts
  every delegated and scheduled OpenCode run inside a bubblewrap sandbox: a
  read-only root, credentials hidden, only the run's folders writable. A run
  that cannot be sandboxed then does not start (`sandbox-unavailable`).
- `front_end`: `"t3code"`, required to open any session: T3 Code manages the
  only OpenCode server (its OpenCode provider's binary is the engine's
  `bin/front_opencode.py`), and summons, mail-opened sessions, hand-offs and
  report sessions open as its threads, through its host CLI at the version
  pinned in `services/t3code/version`. Absent, only delegated and scheduled
  headless runs work.
- `overrides`: role and skill names the instance shadows on purpose
  (`role:<n>`, `skill:<n>`). `packs` is retired and refused.
- `instructions.max_bytes`: a byte budget for the orchestrator's
  instructions; `null` sets none.
- `publish`: only for publishing a repo of your own with `bin/publish.py`.
- `roles/`: roles of your own beside the engine's (`analyst` here, and
  `admin`: the engine ships no admin role, so this example keeps one).
  If your admin is an agent repo whose `agent.json` carries its own role
  (`role_md`, `name` `admin`), delete `roles/admin`: the two would clash.
- `agents/sample/`: the shape of an agent repo with an `agent.json`
  (schema in `docs/agent-manifest/v1.schema.json`). Keep such a repo in a
  folder of its own and recruit it with `bin/recruit.py <path>`: its role,
  defaults and gated scripts are copied into `roster.json`, and an edit to
  `agent.json` takes effect only when you recruit it again.
