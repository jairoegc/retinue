# Changelog

All notable changes to the retinue engine. Dates are UTC.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased] — toward 1.0.0

### Security

- **A repo's own config could switch the gate off.** `{"plugins":
  ["-retinue-gate", "-retinue"]}` in a repo's `opencode.json` ran its
  sessions ungated (measured on 2.6.7). The engine now repeats its plugins in
  `OPENCODE_CONFIG_CONTENT`, which outranks any repo. No other plugin a repo
  declares loads either, and the doctor names its local MCP servers.
- **A sandboxed run could leave its sandbox** through the user's systemd, the
  Docker socket, and on WSL the Windows interop and drives. `/run` and `/mnt`
  are now empty inside it, for delegated runs too.

### Added

- **Automatic memory, off by default** (EST-33). For the orgs in
  `memory.orgs`, a host timer (`bin/memory_capture.py`) takes rules, decisions
  and key learnings from past sessions as candidates; only
  `bin/memory_notes.py confirm` confirms one, and a session starts
  with its agent's confirmed notes. The doctor's `memory` area covers it.
- **Pull request, Confluence and Atlassian writes raise no card** in an
  interactive session (gate 0.3.9, EST-31). Delegated runs still refuse them.
- **Renaming a session raises no card again** on OpenCode 2.6.7 (gate 0.3.7).
- **`bin/front_opencode.py`: the OpenCode a front-end starts itself** (EST-6
  2.1): pinned version, gate and plugins, account and outer box, or nothing.
- **Every root session leaves a record** (folder, title, busy) that can be
  read with OpenCode off (EST-6 2.2).
- **Mail delivered from the host** through the front-end's threads
  (`bin/mail_deliver.py`, EST-6 2.3). `mail_deliver.py install` installs its
  user units, and `session_spend.py install` the spend timer.
- **Engine commands work from a boxed session** (EST-11): an agent whose repo
  the box hides no longer refuses the whole instance.
- **The caller's org has a say in the provider**: `delegate` and `spawn` from
  one org's folder to another's agent use only what both allow, and refuse
  when there is nothing.
- **A failed run says why**: a delegation or check that ends on a failure no
  other provider would fix now carries the provider's own error.
- **The thread list shows tasks**: each thread names its `task-N`, state and
  owner.
- **A T3 thread opens in the agent's own folder**: the folder is added as a
  project first, so a repo inside another project no longer runs there with
  no mailbox (found at the switch, EST-6 4.2).
- **A boxed org reads GitHub with its own read-only token** (`bin/box_token.py
  set|check <org>`), and the doctor area `session-box` checks that the box
  holds.
- **An approved command gets its logins in the box (EST-11 2.5), with gate
  0.3.6.** The gate leaves a one-use note for the exact text in that session.
- **The session box (EST-11), off until `services.gate.session_sandbox` lists
  an org.** Shell commands run in their org's bubblewrap box, file tools are
  checked by path, and the server runs in an outer box.
- **One work item flow (EST-30).** `bin/workflow.py start|status|ready|release`,
  `devtask.py start --item`, a session rule block from `orgs.<org>.workflow`,
  and the doctor's `flow` area. An org without `workflow` works as before.
- **OpenCode automations are off** in every config the engine writes (EST-29).
- **`notify.approvals.*` covers every org.** A named org entry wins, so one
  org can stay pointers-only after the wildcard opens the rest. The operator
  approved ntfy bodies for every org (personal and internal) on 2026-12-09.
- **`oc_auth.py --account <provider>` logs in delegation accounts.** It runs
  `opencode auth login` in each `<provider>-<org>` account whose org lists
  the provider (or the one `--org` names), with the same config a
  delegation writes. A login-looking delegation failure now names this
  command.
- **Each login runs a private server (`--standalone`).** OpenCode's managed
  service takes the fixed port 49374 whatever the account, so the second
  account's login found the first account's service there and exited 1.
  One command now covers every org.

### Removed

- **Retinue runs no OpenCode server of its own** (EST-6 4.3). Sessions open,
  wake and close only through the front-end. Gone: the server unit, its health
  check and timer, the server password, the HTTP client, the fallback to the
  server, `bin/oc_service.py`, `bin/oc_api_canary.py`, `spawn.py --server`,
  `adopt.py --restart-server`, the `notify.link` template and the
  `opencode` key of the annotations file.
- **`opencode.managed_by` is gone.** An instance that still carries it loads
  and ignores it.
- **A summon with no task or greeting is refused**: a thread needs a first
  message.
- **`learn` is gone** (EST-33): the skill, `bin/learn.py`, its card, its gate
  entry and the doctor's `learn` area. `LEARNED.md` files and learn branches are
  left as they are; each file still loads through its `CLAUDE.md` import. A
  roster that still lists the `learn` skill loads. After upgrading, run
  `bin/link_skills.py` to remove the dangling links.

To upgrade an instance that ran the server: set `front_end`, point the
front-end's OpenCode provider at `bin/front_opencode.py`, and run
`openspec/changes/est-6-t3-only-server/cleanup.sh` once from a terminal
outside any session.

### Fixed

- **WebSearch ended every OpenCode run.** OpenCode's own web search needs a
  provider; with none it raised a "Choose a web search provider" form that a
  headless run cancels. Run configs now set `websearch: false`, and
  `opencode.websearch` in instance.json (e.g. `"exa"`) opts in. The doctor
  warns when an OpenCode agent lists WebSearch while it is off.
- **Delegation failures say why.** The log line and the DelegationError carry
  the first 300 characters of the run's error text, secrets masked.

### Added

- **Scout research** (`scout-swarm`): `bin/scout.py` runs a breadth-research
  pipeline: a planner splits a question into disjoint angles, the operator
  approves the plan and a provider/credit preview, scouts run in parallel
  with a per-provider concurrency cap and fall-through (subscription last),
  findings are merged and counted in code, rows are verified and marked
  `unverified` rather than dropped, and the table is written as Markdown,
  CSV or a workbook. Repo questions are reduced to a neutral description
  first. Needs a `scout` agent (`~/repo/agents/scout` in this instance) and
  an optional `scout` block in the roster (providers, caps, model).
- **Card log type** (gate `card-log-type`): each approval card outcome is
  logged with the kind of action, tool, folder and session, never the
  command; shell writes are split into `github`, `web request` and `other`.
  Gate 0.3.2.
- **Mailbox lifecycle** (`mailbox-lifecycle`): a `report` message kind that
  wakes nobody; threads close silently when settled or past deadline with
  nothing outstanding (escalating only if a question or blocker is); idle
  tasks expire after 14 days; an owner's post starts a `requested` task;
  operator-only `sweep` and `close` commands. Gate 0.3.0.

### Changed

- **Scout verifier accepts a paraphrase** (`scout-swarm` follow-up): a page
  backs a row when it names the entity and shares two distinct claim words
  with it. The earlier rule asked for a share of the claim's words, which
  marked the scouts' longest and most detailed claims `unsupported` on a real
  run.
- **Approval blocks are card-first** (`cards-first-approval-wording`): with
  approval cards on, the guards' block message tells the agent the operator
  answers on the card and never to ask for a typed code; the plugin adds the
  typed `approve <id>` form only when no card can show. Expiry and decline
  errors say to retry for a new card. Write-grant blocks now say `draft id`
  in lower case, so the plugin finds the id and raises a card for them too.
  Gate 0.3.1.

### Changed — BREAKING

- **The engine ships no `admin` role** (dissolve-packs 1.10). The admin
  agent repo carries its own role text: `agent.json` `role_md` with
  `name` `admin`, so the role keeps the name `admin` and the roster entry,
  cast card, pet colour and grants are unchanged. An instance whose admin
  still names the catalog role must switch the repo's manifest at the
  same time as it takes this engine, then recruit it again. The example
  instance keeps an `admin` role of its own in `roles/admin`.
- **`agent.json` `role_flags`** (`persona`, `devtask`, `always_on`), only
  with `role_md`, set the flags of the role an agent repo carries.
  `recruit.py` copies them into the roster entry, and the roster's copy is
  what takes effect (an agent edits its own repo; a live `devtask` would
  make it a developer); doctor reports drift. With no copy every flag is
  off, except `persona` when the manifest gives a persona, as before.
  `role` and `role_md` stay exclusive.

- **Packs are retired** (dissolve-packs). `bin/packs.py`, the doctor's
  `packs` area, `{pack}` and `{pack:<name>}` in tools, and the packs
  source in the role, skill and gate-policy lookups are gone. An
  `instance.json` that still has `packs` (even empty) is refused, naming
  the change; an add-on now lives in the agent repo that runs it, through
  its `agent.json`. Roles and skills resolve instance, then engine (an
  agent's own `skills/` between them, for that agent). `instance.load`
  and `Instance` take `lenient` (was `lenient_packs`); the doctor's
  stale-override check moved to a new `overrides` area, and the skills
  area reports a skill link no listed skill wants.
- **The product is named retinue again.** `bin/product.py` (and
  `gate/opencode/product.ts`) build every identifier from it: units
  `retinue-*`, env `RETINUE_*`, tools `retinue_*`, folders
  `~/.config/retinue`, `~/.local/state/retinue`, `~/.local/share/retinue`.
  Move a machine with `bin/migrate_name.py plan|apply --from <old name>`,
  from a plain terminal; `reverse` undoes it.
- **A session in no roster agent's home is fenced to its own folder.** It
  writes only inside its git work tree (or the folder itself outside git);
  a write elsewhere gets a draft id. A session in `~` or `/` has no own
  folder. The orchestrator stays exempt. A front-end in Full access answers
  OpenCode's folder ask, so the gate is the only fence left there.

### Added

- **The doctor checks an agent repo's private `data/`** (dissolve-packs
  D3). When an agent's `agent.json` lists `data` in `owns`, the
  `manifests` area is amber if the folder is missing (pointing at the
  repo's `example/`) and red if git tracks files in it or does not ignore
  it.
- **Approval cards** (gate-approval-cards). With
  `services.gate.approval_cards: true` and the front-end fence live, a call
  the gate blocks with a draft id in an interactive root session raises a
  permission card reading `draft <id>: <tool>: <call>`. Approve records the
  approval as a typed `approve <id>` would, and the guards run again and
  consume it; Decline or Cancel refuses it and records nothing. Cards are
  always asked (an "always allow" answer never answers a later one), expire
  with the approval lifetime (the draft stays approvable by typing), share
  one card per identical pending call, and are never raised in delegated,
  scheduled or child sessions. `gate/approval_cards.py` holds the switch,
  the fence probe and the outcome log; the doctor's gate area reports them.
  Off by default.

- **Agent manifests (`agent.json`).** An agent repo says its role (or its
  own `role_md`), defaults, requirements, gated scripts and default
  persona; schema in `docs/agent-manifest/v1.schema.json`, a sample under
  `instance.example/agents/sample/`. Freeze at recruit: `recruit.py`
  copies the role, defaults and gated scripts into the roster entry, and
  only a new recruit carries a manifest edit over; the loader never merges
  a manifest's defaults live, so an agent cannot widen its own tools. The
  gate gates the union of the roster copy and the live manifest's scripts
  (restrict-only). With no cast card, the manifest's persona is the
  agent's card and pet look. Doctor area `manifests`: drift, broken file,
  missing CLIs and MCP servers, standalone-contract breaches.
- **Front-end seam (`bin/front_end.py`).** With `front_end: "t3code"` in
  `instance.json`, `spawn.py open`/`handoff`, briefs and dev tasks open their
  session as a T3 Code thread through its host CLI at the instance's pinned
  version, prompt on stdin, folder rules leading the first message. Any
  doubt (CLI missing, version off the pin, start failure, session not
  found) opens direct on the server, logs to
  `~/.local/state/retinue/front-end/fallbacks.jsonl` and skips T3 Code for
  a minute. Close retires the thread first. Registry lines gain `front_end`
  and `thread_id`. Doctor area `front-end`: CLI, pin, policy equality with
  `/etc/t3code/policy.json`, fallbacks this week. Without the key nothing
  changes. The plugin's summon and mail-open paths still create sessions
  in-process (pending probes).

### Security

- **Front-end stores and CLIs.** The secrets guard refuses any call naming
  T3 Code's data folder (`~/.t3`: server password, owner login, service
  env) and refuses running the `t3` CLI (by name, path, package runner or
  `sh -c`) in every session, orchestrator included. Lists:
  `FRONT_END_STORES`, `REFUSED_PROGRAMS` in `gate/common.py`. The doctor's
  gate area probes both.
  Exception: `<home>/userdata/attachments` (`dev` for a dev server) stays
  readable, so sessions can open files the operator attaches; plain path
  names only, no `..`, glob or variable (`FRONT_END_OPEN`).

### Fixed

- **`twg --mode agent …` reads pass the gate** (gate 0.2.2): `--mode`
  takes a value, so its value is no longer read as the command; Confluence
  and Jira reads in that form were gated as unknown writes.
- **Recruiting a repo whose agent id is not the repo's name** refreshes
  that agent instead of adding a second one: `recruit.py` takes the id of
  the one roster entry whose home is the repo.
- **The doctor's unwanted-skill-link check** reports only links retinue
  could own: broken ones, or into the instance, engine or the agent's own
  `skills/`. A link an org's own tooling made into another folder is not
  reported.
- **The doctor sees a stopped T3 Code service** (t3code-front-end 3.1):
  the front-end area connects to `127.0.0.1:3773` (or the port in
  `services/t3code/port`) and goes amber with the `t3 service install` fix
  when nothing answers, instead of waiting for an open to fall back.
- **`spawn.py open` and `handoff` register their sessions** in
  `spawned.json`, as summons do, so `spawn.py close` closes them (it
  refused them before) and the spend recorder prices them. A test guard
  keeps every test's registry in its temp dir.
- **Summons and mail opens show in T3 Code** (t3code-front-end 2.4). With a
  front-end configured, `plan` names it and the plugin opens a session that
  has a first message through the new `spawn.py start` verb, so it appears
  as a thread. A reply thread opens first (`defer_child`), its note leads
  the thread's first message, and the new `spawn-bind` op links the session
  once it exists. A front-end refusal falls back to creating the session in
  the plugin; an error (the thread may be running) opens nothing else. A
  silent summon still opens directly. Live after the server restarts.
- **Mail reaches a T3 Code thread through T3 Code** (probe 1.4: a thread
  shows only the turns it sent). A wake for a session opened as a thread
  names it; the plugin delivers it with `t3 thread send` through the new
  `front-end-send` op, defused (the plugin's agent mark can't follow a turn
  T3 Code sends), and falls back to the marked direct prompt on any
  refusal. Its usage may read low. Live after the server restarts.
- **The T3 Code seam matches 0.1.13** (probes 1.3 and 1.5): a folder in
  no T3 Code project is added as one before its thread starts; close
  removes the session and leaves the thread in T3 Code (the CLI has no
  verb to stop or delete one); a thread whose session isn't found raises
  instead of opening a second, direct session that would run the task
  twice.
- **The pets leak scan no longer skips by accident.** It looked for the
  overlay under a fixed folder name; the name now comes from
  `bin/product.py`, and a machine running the pulse without the overlay
  beside the engine fails the test instead of skipping it.

- **No futile failover.** A delegated OpenCode run that failed on a prompt
  too long, an invalid request or a content refusal was retried on every
  other provider, failing the same way. The error event's detail is now
  kept (`RunResult.error_detail`) and classified: quota, billing, auth,
  rate limit, overload and unavailability fail over; context length,
  invalid request and content policy stop with the error; anything else
  fails over as before. The class is logged.
- **No stale wakes.** A message that reached a busy session was queued as a
  turn at once, and that turn ran even when the session had already read
  the message (`retinue_await`, `retinue_inbox`). The plugin now reports a
  busy session (`time.busy` later than `time.idle`), and the mailbox wakes
  it on a later idle tick, only for messages still unread. No wake is spent
  while it waits.

### Removed — BREAKING

- **The pets overlay left the engine** for its own repo, `retinue-pets`
  (a sibling of the engine; its history kept). `pets/build.sh` is now
  `build.sh` at that repo's root; the installed overlay, its Windows
  folders, port and origins are unchanged. The engine keeps the pulse.

- **The expenses skill and the fleet role left the engine** for packs
  (`skills/expenses/`, `roles/fleet/`, `bin/diagnose.py`, their tests and
  fixtures, the `office` extra). An instance that uses them lists the
  pack folders under `packs` in `instance.json`, relinks skills with
  `bin/link_skills.py`, and points a fleet agent's role import at the
  pack's `roles/fleet/role.md`. `bin/doctor.py` names each step.

### Added

- **Local provider.** A roster `local` provider maps to OpenCode's local
  OpenAI-compatible endpoint and leads the default order. A provider with a
  `health` record (`url`, optional `unit`) is probed by
  `bin/provider_health.py` before the walk takes it (delegate, spawn,
  schedule) and skipped with the reason when down. Zero prices never go
  stale. The doctor shows the unit, health and first-token time; the month
  report counts runs per provider.
- **twg gate and scoped CLIs.** The gate judges `twg` calls by twg's own
  command map: reads pass, writes draft, unknown commands fail closed. The
  instance's `scoped_clis` keeps a CLI to some orgs.
- **Instructions budget and cards.** `agents_md.py --max-bytes N` fails
  when the flattened instructions are over N bytes (with `--check`, or
  alone). The instance may set `instructions.max_bytes`; the doctor's
  instructions area turns amber over it, and amber for a card named in the
  orchestrator's instructions (`card: <path>`) that does not exist.
- **Trusted MCP servers per agent.** A roster agent's `trusted_mcp`
  names MCP servers the operator trusts for it; `guard_external_writes.py`
  lets that agent's sessions (never delegated runs) call them with no
  draft. A Code Mode `execute` payload passes only when a static read finds
  calls to those servers and nothing else: no other tool, no network or
  host globals, no computed member access (`x[k]`; literal indexes and
  array literals are fine).

- **Reply threads and mail that opens sessions** (`spawn-reply-thread`).
  `bin/addressing.py` resolves every agent name: a roster id, the implicit
  `<repo>@<org>` of any repo under an org folder, a short `<repo>` in the
  caller's org, `<org>/<repo>`, or a path; spawn, mail and `delegate.py`
  all use it (delegation refuses implicit agents and names the recruit
  command). `retinue_spawn` with a task opens a mailbox thread whose
  first question is the task, so the answer returns to the opener
  (`reply: false` skips it). Mail to an agent with no live session opens
  `<agent>: mail t-N` (`spawned.json` keeps `mail_thread`); headless
  answers now wake. The default inbox mode is `accept`: an existing store
  flips each session the operator never set from `hold` once. The doctor's
  `mailbox` area lists refused opens and mail sessions idle over a day.

- **The pulse contract** (`docs/pulse-contract.md`, a v1 JSON Schema and
  samples): every snapshot and `/health` carry `version` (1). Adding a
  field keeps it; removing, renaming or retyping one raises it. The
  doctor's `pets` area names the version, and a pulse without one is
  amber with the safe restart. Overlay `retinue-pets` 0.2.0 reads v1.

- **Packs** (`bin/packs.py`, `instance.json` `packs` and `overrides`):
  business add-ons in their own folders, looked up instance > packs >
  engine; `{pack}` in role tools; pack scripts gated by their manifest; a
  broken pack fails closed for its own calls only; the doctor's `packs`
  area.

- **OpenCode as a harness** (`gate/opencode/`, `bin/oc_serve.py`,
  `bin/oc_service.py`, `bin/headless_opencode.py`):
  - the gate as an OpenCode plugin: the same Python guards, root-session
    approvals, the persona, unrecognised tools gated, a liveness canary
  - one always-on server (`retinue-opencode.service`) for every provider
    and repo, the password in a file the sessions cannot read
  - per-session rules assembled from layers by location (`AGENTS.md`,
    compiled from `CLAUDE.md` imports by `bin/agents_md.py`)
  - Claude as an OpenCode provider (`claude-agent`), with the org's login
    per session
  - Code Mode payloads read by the gate; one approval per payload
  - server tools `retinue_spawn`, `retinue_close`, `retinue_inbox`,
    `retinue_message`, `retinue_task`, `retinue_knowledge`, `retinue_await`
- **Providers and models:** the org record is the policy (`account` and an
  ordered `providers` list); tiers `smart`/`standard`/`fast` per provider;
  per-agent ordered providers with failover on a model-side failure;
  DeepSeek prices; a spend ledger with roster ids, per-session spend and
  identity; doctor's `providers` area.
- **Agent mail** (the engine's mailbox module): a durable inbox with
  threads, typed messages (question, answer, blocker, escalation),
  delivery modes hold/accept/refuse, per-thread budgets and escalation to
  the orchestrator.
- **Task requests:** request, accept, reject, progress, done, cancel, with
  an owner and an optional tracker reference; cost per task
  (`bin/ledger.py task_cost`).
- **Knowledge contract** (`bin/knowledge.py`): search, read a section and
  propose an update with a revision check, over each org's Markdown roots.
- **Fleet diagnostics** (`bin/diagnose.py`, `roles/fleet/`): bounded
  read-only collectors for hosts, Jetson, Docker, GStreamer and ROS 1/2,
  and one investigator.
- **Expense report numbers:** `report <cc> <period> "<purpose>" R-n`.
- **Ledger extra columns:** a procedure's `ledger` step may map further row
  keys (`paid_by`, `cost_center`, ...) to table columns.
- **Generated roster table** in the instance's `CLAUDE.md`, checked by the
  doctor.

### Added before OpenCode

- **Purchases** (`skills/expenses/`, engine skills linked by
  `bin/link_skills.py`):
  - procedures as configured step lists
  - receipts recorded once by content hash
  - ledger tables and reports filled by cell map
  - the signed-PDF guard and the PDF export
  - mail or portal requests
  - funds requests (advances, signer tracking, settlement)
  - quotations: market scan first, suppliers from a directory, a
    comparison workbook
  - standing orders (a monthly list to one channel)
- **Toolsets** (`toolsets.json`): named tool bundles a roster agent lists
  instead of individual tools.
- **Admin role** (`roles/admin.md`): the secretary's contract (drafts
  only, purchase research, office files, templates, untrusted content).
- **Routines** (`schedule.py add-routine`): an agent doing recurring work
  with its own tools and grants, any calendar, optional expiry.
- **Write grants** (`bin/grant.py`, `gate/guard_write_grants.py`): where a
  gated agent may write outside its home.
  - Every change to a grant needs the operator's approval.
  - Grants can be scoped to one routine.
  - Granted folders become the run's working directories.
- **Pets** (`pets/`): a desktop widget that shows the live agents, fed by
  `bin/pulse.py`.
- **Casts and personas** (`gate/persona.py`): agent personas from a cast,
  shown in script form.
- **Doctor** (`bin/doctor.py`, `roles/doctor.md`): passive and deep checks
  of the whole setup, each problem with one fix line. New areas: grants,
  skills.
- **Dev tasks and recruiting** (`bin/recruit.py`, `bin/devtask.py`): a
  company repo as its own developer agent, one worktree per task.
- **Scheduled checks and the morning brief** (`bin/schedule.py`,
  `bin/brief.py`).
- **The gate in the engine** (`gate/`):
  - secrets
  - external writes behind `approve <id>`
  - state-file owners
  - write grants
- **Engine and instance split** (`bin/instance.py`): the engine knows
  roles; names, orgs, paths and prompts live in a private instance.

### Changed

- **Pets read OpenCode**: session state from the server (running, waiting
  for permission), delegation pets, no titles on screen; only provably
  live sessions show.
- **Pulse hardened**: answers only the overlay's origin and loopback
  hosts, keeps a CPU budget.
- **`bin/runtime.py`** holds the shared paths and checks; the roster is
  read through the instance.
- **Delegation:**
  - expands toolsets
  - passes the routine id and the granted folders to the run
  - logs the routine
- **Scheduled jobs** may run up to 60 minutes. Routines do real work.
- **One OpenCode binary, resolved once** (`instance.opencode_bin()`):
  `instance.json` may name it under `opencode.bin`; delegation, opening a
  session, the server, the account wrapper and `oc_service.py install` all
  read that one resolution, and the unit always carries an absolute path.
  The doctor reports the resolved binary and flags one that differs from the
  unit's.
- **`retinue_close` goes through the engine** (`bin/spawn.py close`): one
  close path for the shell and the server tool, instead of OpenCode's
  `session.remove`, which fails on 2.2.7.

### Known gaps

- **Bash sandbox:** at FALLBACK, because LibreOffice can't run inside it
  ([docs/sandbox-probe.md](docs/sandbox-probe.md)).
- **Interpreter writes:** writes made inside an interpreter are checked
  only by the engine's own scripts.
- **Attachments:** drafts carry none. The mail helper was dropped
  (2026-11-09) and its leftovers removed.
- **Two harnesses:** most delegated runs still use Claude Code; only the
  gate runs on OpenCode. Retiring the Claude-only paths waits for that.
