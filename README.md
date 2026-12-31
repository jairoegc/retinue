# retinue

A personal team of Claude Code agents you delegate to: an orchestrator that
decides who does the work, specialists that each live in their own repo, a
gate that stands between them and anything external, and a scheduler that
brings results to your phone.

Retinue is the engine. It knows **roles**, never names. Your agents' names,
personas, organizations, paths and prompts live in a private **instance**
repo that you own. The same engine can run a team called anything, from a
plain "planner / admin / docs" office to a themed crew.

> **Status:** pre-1.0. Linux with systemd user services only (WSL2 works).
> Agents run on Claude Code or OpenCode, behind the same gate; see
> [Providers](#providers) and
> [OpenCode (in progress)](#opencode-in-progress). See
> [Known gaps](#known-gaps).

## Contents

- [How it works](#how-it-works)
- [Related repositories](#related-repositories)
- [Requirements](#requirements)
- [Quick start](#quick-start)
- [Set up an instance](#set-up-an-instance)
- [Using it](#using-it)
- [Providers](#providers)
- [OpenCode](#opencode)
- [Instance layout](#instance-layout)
- [Repository layout](#repository-layout)
- [Developing the engine](#developing-the-engine)
- [Security notes](#security-notes)
- [Known gaps](#known-gaps)
- [Credits](#credits)
- [The name](#the-name)
- [License](#license)

## How it works

```
 you (terminal or phone)
   │
   ▼
 orchestrator ── session in your instance repo, rules from this engine
   │
   ├─ bin/delegate.py <agent> "<prompt>"
   │     runs `opencode run` inside that agent's own repo, so the agent loads
   │     its own instructions and skills under the gate. It returns drafts,
   │     never writes externally
   │
   ├─ bin/spawn.py open|handoff
   │     a named T3 Code thread, open from any device
   │
   └─ bin/schedule.py add|add-routine|list|remove
         systemd timers: an optional daily brief, bounded checks you ask
         for ("tell me when ticket 123 reaches QA"), and routines: an agent
         doing recurring work with its own tools ("the weekly report every
         Monday")

 gate ── the retinue-gate product's hooks (pinned in gate.pin.json),
         installed in every agent repo: blocks
         secrets, state writes by the wrong owner, writes outside an
         agent's home and its write grants, and any external write without
         your `approve <id>`
```

| Role | Does |
|---|---|
| orchestrator | Takes your request, delegates, answers once with attribution |
| gate | Reviews drafts and classifies content. Its hooks enforce approvals |
| planner | One per organization: tickets, status, what's next |
| docs | ADRs, runbooks, where a document belongs. Drafts only |
| swarm | Bulk, low-judgement work on cheaper providers, within a budget |
| doctor | Checks the setup and proposes fixes. Read-only ([roles/doctor.md](roles/doctor/role.md)) |
| developer | One per recruited repo: that repo's senior developer, inside its company's rules |

An instance adds roles of its own in its `roles/` folder (see
`instance.example/roles/analyst`); the engine needs no code that names them.
An agent repo can also carry its own role: its `agent.json` gives `role_md`
(the role text) and `role_flags` (`persona`, `devtask`, `always_on`), and
the role is named after the manifest's `name`, for that agent only. The
secretary works this way: its repo's manifest is named `admin`, so its role
is `admin`, and the engine ships no admin role (the example instance keeps
one in `instance.example/roles/admin`).

An organization's own repos stay theirs: retinue **attaches** them as
agents and never copies their content. An organization the instance
doesn't mark `public` is treated as private.

## Related repositories

Checked out side by side, e.g. under `~/repo/agents/`:

| Repo | Holds |
|---|---|
| `retinue` | this engine |
| `retinue-gate` | the approval gate as a standalone project; the engine pins one version in `gate.pin.json` (`bin/gate_pin.py show`) |
| `retinue-casts` | personas (the `cast` named in `instance.json`), CC BY-SA 4.0 |
| `retinue-pets` | the optional desktop widget and its pulse |

Your private instance and your agent repos are separate repos of your own.

## Requirements

- Linux with systemd user services, and lingering enabled
  (`loginctl enable-linger`) so units survive logout.
- Claude Code logged in with a claude.ai subscription. Delegation refuses
  to run when `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` or
  `ANTHROPIC_BASE_URL` is set.
- Python 3.10+ and [uv](https://docs.astral.sh/uv/).
- Optional, to work on the OpenCode gate plugin: [bun](https://bun.sh) for
  its tests, and OpenCode 2.2.x to try it. Neither is needed to run the
  engine.

## Quick start

The shortest path to a working orchestrator. Each step is explained under
[Set up an instance](#set-up-an-instance).

```bash
git clone <engine-url> ~/repo/agents/retinue
cd ~/repo/agents/retinue && make install          # uv sync

cp -r instance.example ~/repo/agents/my-retinue    # your private instance
cd ~/repo/agents/my-retinue && git init
mkdir -p ~/.config/retinue
ln -sfn ~/repo/agents/my-retinue ~/.config/retinue/instance
ln -s ~/repo/agents/retinue/bin bin
printf '# My orchestrator\n\n@%s/CLAUDE.md\n' ~/repo/agents/retinue > CLAUDE.md

python3 bin/instance.py check                      # validate the instance
python3 bin/doctor.py                              # check the whole setup
```

Then edit `instance.json` and `roster.json`, start `claude` once in the
instance repo and approve the external import, and gate each agent repo
(step 4 below).

## Set up an instance

1. **Create your instance repo** from the example, and make it private:

   ```bash
   cp -r instance.example ~/repo/agents/my-retinue
   cd ~/repo/agents/my-retinue && git init
   ```

   Edit `instance.json` (your name, time zone, orgs, the orchestrator's
   display name, the gate and swarm bindings), `roster.json` (one entry per
   agent: role, persona, home repo, tools, turn cap) and `prompts/`.

2. **Point the engine at it.** One symlink, read by shells, timers and
   front-end sessions alike:

   ```bash
   mkdir -p ~/.config/retinue
   ln -sfn ~/repo/agents/my-retinue ~/.config/retinue/instance
   ```

3. **Run the orchestrator from the instance.** Link the engine's `bin` and
   import its rules:

   ```bash
   cd ~/repo/agents/my-retinue
   ln -s <path-to-retinue>/bin bin
   printf '# My orchestrator\n\n@<path-to-retinue>/CLAUDE.md\n' > CLAUDE.md
   python3 bin/instance.py check
   ```

   Add a named roster table below the import. Personas come from a
   cast: clone `retinue-casts` next to the engine and set `cast` in
   `instance.json` to one of its folders (the example uses `office`). Then start `claude` once in the instance repo and **approve the
   external import**. Until you do, every session there, scheduled runs
   included, silently runs without the engine's rules.

4. **Gate every agent repo.** Copy the `hooks` block of
   `gate/settings.example.json` into each agent repo's
   `.claude/settings.json`, replacing `<path-to-retinue>`. For repos you
   don't own, use the untracked `.claude/settings.local.json` and list it
   in that repo's `.git/info/exclude`. Delegation refuses any repo without
   the gate.

   Approvals work from your own prompt only: when a write is blocked with
   a draft id, reply `approve <id>` on a line of its own, and the
   identical call runs once within 10 minutes.

5. **Reach agents from your phone.** Every session is a
   [T3 Code](https://github.com/pingdotgg/t3code) thread; open T3 Code from
   the phone over your private network. Set `front_end` to `"t3code"` in
   `instance.json`, record the pinned version in
   `services/t3code/version`, and point T3 Code's OpenCode provider at
   `<engine>/bin/front_opencode.py` as its binary, with no server URL. Then
   install the two host timers: `python3 bin/mail_deliver.py install` and
   `python3 bin/session_spend.py install`.

6. **Give agents their tools and skills.** In `roster.json`, an agent can
   list `toolsets` (named bundles from `toolsets.json`: `office`,
   `mail-read`, `mail-draft`, `calendar-read`, `web-research`,
   `docs-search`, …) instead of long tool lists, and engine `skills`
   (folders under `skills/`). Link the skills into the agents' repos:

   ```bash
   python3 bin/link_skills.py
   ```

7. **Schedule a daily brief** (optional). Write `brief/preferences.md`
   in the instance yourself (it is your configuration; agents never write
   it), set `calendar` in `brief.json`, then:

   ```bash
   python3 bin/schedule.py add-brief
   ```

## Using it

| You say | The orchestrator runs |
|---|---|
| an ordinary question or task | `bin/delegate.py`, then answers with attribution |
| "open a session with the planner on X" | `bin/spawn.py open <agent> "<title>" "<task>"` |
| "tell me when X", "check X every …" | `bin/schedule.py add <id> "<calendar>" "<title>" "<task>" <until>` |
| "have the admin do X every Monday" | `bin/schedule.py add-routine <id> <agent> "<calendar>" "<title>" "<task>" [<until>]` |
| "what's scheduled", "stop the X check" | `bin/schedule.py list` / `remove <id>` |
| "let the admin write in <folder>" | `bin/grant.py add <agent> <path> [--routine <id>]`, after your `approve <id>` |
| "how much have the agents used" | `bin/usage_report.py [days]` |
| "what does the org's documentation say about X" | agents read it with `retinue_knowledge` (server) or `bin/knowledge.py search\|read <org> ...`; a change is a draft from `propose`, never an edit |
| "recruit <repo>" | `bin/recruit.py <repo path>` |
| "have <repo> build / fix X" | `bin/devtask.py start <agent> "<title>" "<task>" <branch>` |
| "have <repo> build / fix X on Copilot" | the same with `--provider copilot`: headless, blocks until done, returns commits and a summary; the org's provider list must include copilot |
| "which providers may see my data", "allow X for org Y" | the `org_providers` lists in `roster.json`; `bin/doctor.py --area providers` prints and checks them (see [Providers](#providers)) |
| "doctor", "is everything OK" | delegates to the doctor agent, or `bin/doctor.py` |

**Checks and routines.**
- A check is read-only and bounded on purpose: an expiry of at most 30
  days, at most 6 runs a day, at most 5 active.
- A routine is an agent doing recurring work with its own tools and
  grants: any calendar, expiry optional, at most 6 runs a day.
- Both run headless, can't use approvals, and reach your phone only when
  they have something to report or a run failed.

### Write grants

A gated agent writes only in its own repo, plus the folders you grant it.
`grant.py add` is an external write: the gate blocks it until your
`approve <id>`, and no agent can edit the grants file. A grant can be
limited to one routine. Granted folders also become the run's working
directories, so the agent can run commands there.

### Atlassian through twg

The gate judges each Teamwork Graph CLI (`twg`) call by the label `twg` gives
that command in `twg help-map --all -o json`: a read passes, a write needs
your `approve <id>`. An unknown label, a command missing from the map, or no
usable map at all also needs approval. Help, `--version`, `doctor`,
`help-map` and `whoami` always pass. The map is cached in the engine's state
folder and rebuilt when the `twg` binary changes; no agent can touch the
cache.

To keep a CLI to some orgs, list them in `instance.json`:
`"scoped_clis": {"twg": ["acme"]}`. A session outside those orgs is refused
outright, with no draft id. The doctor's gate area reports whether the map
builds.

### Add-ons live in agent repos

A business add-on (a skill, a role, the scripts it runs) lives in the repo
of the agent that runs it, described by that repo's `agent.json`: its own
`skills/<name>/` resolve for that agent (after the instance's, before the
engine's), `role_md` gives that agent its role text, and `gated_scripts`
names the scripts the gate must gate. Such a repo works on its own, without
retinue. Packs, the earlier mechanism, are retired: an `instance.json` that
still lists `packs` is refused with a pointer to the fix. A role or skill
name the instance and the engine both offer must be listed in `overrides`
(`skill:<name>`, `role:<name>`).

### Pets

The pets are an optional desktop widget (Tauri, Windows host over WSL)
that shows the live agents as small sprites. The overlay and its pulse
live in their own repo, `retinue-pets`, checked out beside the engine; it
builds, tests and releases there, and owns the pulse unit
(`retinue-pets-pulse.service`) and the stream contract. The engine keeps
only the annotator (`bin/annotate.py`, writing the agents, looks, health
and limits to `~/.local/state/retinue/annotations.json` on the spend tick
and on demand) and the doctor's `pets` area, which judges the pulse and the
annotator and names the contract version. The two meet only through the
annotations file and the pulse's stream.

### Recruit a dev repo

`bin/recruit.py ~/repo/<org>/<repo>` makes the repo its own senior
developer, `<repo>@<org>`. The only thing it writes into the repo is the
gate's hooks, in the untracked `.claude/settings.local.json`, which it
lists in `.git/info/exclude`, so `git status` stays clean.

The first recruit in an org asks you once about that org's onboarding:
- **A skill:** its name and, if it needs one, a source the engine passes
  on verbatim (`--onboarding <skill>[@<source>]`).
- **Nothing** (`--onboarding none`).

Retinue never scans repos for skills, and never brings its own process
into a company's repo. With an onboarding skill recorded, the repo's first
dev task runs the company's onboarding.

### Dev tasks

`bin/devtask.py start` gives a feature its own git worktree and branch,
next to the repo, from the org's base branch. It opens a background
session there that you can follow and answer from your phone. The agent
edits, tests and commits on that branch freely. **Push, pull or merge
requests, and ticket transitions wait for your `approve <id>`.**

`devtask.py list` shows progress. `devtask.py close <task>` removes the
worktree once the branch is merged. It refuses while there's uncommitted
or unmerged work, unless you say `--discard`, which still keeps the
branch.

### Memory

Off by default. Name the orgs in `instance.json`, then install the timer:

```bash
# instance.json: "memory": {"orgs": ["personal"]}
python3 bin/memory_capture.py install       # hourly, on the host
python3 bin/memory_notes.py list            # candidates
python3 bin/memory_notes.py confirm personal:12
python3 bin/memory_notes.py archive personal:7
```

Code takes notes from roster agents' past sessions; the local model only joins
repeats, and no plan tokens are spent. Only you confirm a note; the list shows
first what the most sessions repeated. A session starts with up to 4 KiB of its agent's confirmed notes and
finds the rest, labelled by status, in its memory search. A note is never an
approval or a rule.

### Check your setup

`bin/doctor.py` checks the whole setup for free:
- the instance and prompts
- the external-import approval
- the gate in every agent repo, including whether it covers shell pushes
- the phone units and timers
- dev tasks
- provider lists (the `providers` area, see below)
- agents whose runs keep failing

Each problem comes with one fix line. A fix marked **safe** (local,
idempotent, reversible) is one the orchestrator may run without asking.

`--deep` also proves the setup works:
- a secret-path probe through every repo's own hooks
- every prompt rendered
- installed units compared with the engine
- a PONG from each agent, its only use of your plan's quota

## Providers

Each organization names an ordered list of the providers it may use. The list
is both allow-list and preference: a session may choose any member, and
delegation takes the first available member in that order. The account (whose
Claude login `subscription` means) stays in the instance's `orgs.<org>`, not in
this list.

`roster.json` records the lists:

```json
"org_providers": {
  "acme": ["subscription", "copilot", "free"],
  "personal": ["free", "deepseek", "codex", "copilot", "subscription"]
}
```

One table in `bin/provider_policy.py` maps roster ids to OpenCode ids:

| roster | OpenCode |
|---|---|
| `subscription` | `claude-agent` |
| `copilot` | `github-copilot` |
| `free` | `opencode` |
| `deepseek` | `deepseek` |
| `codex` | `codex` |

Rules, all checked by `bin/provider_policy.py`:

- Every organization the instance defines has a list; a list names known,
  mappable provider ids once each, and only organizations that exist.
- An agent's `provider` is in its organization's list. `subscription` is
  always a valid id, but the list decides whether an agent may use it.
- A folder in no organization uses the personal default:
  `free, deepseek, codex, copilot, subscription`.
- A phone-reachable agent is no longer special: reachability belongs to the
  server. Approval records, data classes and `provider_order` are gone.

Where it is enforced today:

- `bin/doctor.py --area providers` prints the matrix (each organization, its
  list and the OpenCode ids) and reports every problem with a fix line.
- `bin/session_context.py` refuses an OpenCode session whose provider is not
  in its organization's list, before any file is read.
- `bin/delegate.py` and `bin/spawn.py` refuse to run an agent whose own
  record breaks a rule, naming the reason, for that agent only.
- The check is deliberately **not** in the roster loader: every script,
  including the gate's hooks, loads the roster, and a policy mistake must
  never make the gate fail closed on every call.

## OpenCode

Agents can run on [OpenCode](https://opencode.ai) as well as on Claude Code, so
a task can go to another provider and model (a local model, DeepSeek, Codex,
Copilot, Claude itself) behind the same gate. What exists:

- **The gate plugin** (`gate/opencode/`, TypeScript). One plugin that runs the
  engine's own Python guards before every tool call and fails closed, records
  `approve <id>` only from a root session, adds the persona (quietly, never
  blocking), and maps MCP tools by name; a tool it does not recognise starts
  gated. `bin/opencode_gate.py` is a canary: a scripted push must be denied, or
  the gate is reported not live (OpenCode runs ungated if a plugin fails to
  load).
- **Roster fields** `harness: opencode` and `model: <provider>/<model>`.
  `bin/delegate.py` runs such an agent on an isolated account folder (OpenCode's
  own config, data, state and cache per provider and organization; your real
  `HOME` stays), after the canary says the gate is live. `bin/headless.py`
  remains the one place that builds a Claude call.
- **One OpenCode, started by the front-end**, `bin/front_opencode.py`: the
  pinned version with the gate, the plugins, the account environment and the
  outer box, or nothing. No server of retinue's own runs. Claude runs through
  OpenCode's built-in `claude-agent` provider (your own `claude`, unmodified);
  `bin/claude_login.py` picks the right Claude login for each session's
  organization. `spawn.py open` opens an agent as a thread.
- **Per-session context**, `bin/session_context.py`, called by the plugin
  before the model is called: the session's provider must be approved for the
  repo's organization (the roster's approvals), or the session is refused with
  the reason; the rules the session gets are assembled from the `AGENTS.md` (or
  `CLAUDE.md`, with `@` imports flattened by `bin/agents_md.py`) of each folder
  from the organization's folder down to the session's, plus an optional
  operator layer (personal context files listed in the instance) that is
  included only when the provider is approved for the `personal` class. Title
  generation is disabled in the engine's configs because its request bypasses this
  hook.
- A generated `AGENTS.md` mirror of a `CLAUDE.md` can be written and checked with
  `bin/agents_md.py` (and `doctor` flags a stale one), for tools such as Copilot
  and Codex that read `AGENTS.md`.

Not built: a runtime router that picks the provider for a task, and metering of
sessions started by hand in the front-end.

Try the plugin tests (they need bun and fail without it):

```bash
make test-plugin
```

### Account folders

OpenCode keeps its working state in one folder per account under
`~/.local/share/retinue/opencode/`, named `<provider>-<org>` (the one the
front-end starts uses `front-retinue`). Inside:

- `config/opencode.json`: the providers and the gate plugin it loads.
- `data/opencode/opencode.db`: one database that holds the provider logins
  **and** the history of every session.
- `state/` and `cache/`: OpenCode's own scratch space.

Example. You log in to a provider once, with `opencode auth login`, typing the
key at OpenCode's hidden prompt. The key lands in `opencode.db` of that
account folder. From then on, a session working on any repo runs as you. A tool
call that read that folder (`cat ~/.local/share/retinue/opencode/<account>/data/opencode/opencode.db`)
could pull out the key, or the history of another repo's session, and send it to
whatever model that session uses.

Delegated runs read their own accounts, one per provider and org
(`<provider>-<org>`), so the interactive login does not reach them. Log those
in with `python3 bin/oc_auth.py --account <provider>`: one prompt per org
whose provider list names the provider (`--org <org>` for just one). Each
account keeps its own store, so the key is typed once per org.

The secrets guard denies any tool call that
names the folder. It also denies reading `/proc/<pid>/environ`, which would
expose another process's environment.

What it does not stop: it matches text, so a command that builds the path at
runtime gets past it. Ordinary environment variables are visible to a shell
tool (checked), so provider keys go through `opencode auth login`, never
through an environment variable.

### Session box (one OpenCode, several organizations)

Off by default. With an organization listed, every shell command and file tool
of a session in that organization's folders sees its own organization and no
other.

Turn it on one organization at a time:

1. Make a fine-grained GitHub token for the owner of the organization's repos,
   with only **Contents: read** and **Pull requests: read**. Boxed sessions read
   with it. An approved command, such as a push, uses your own login.
2. Store and check it in your own terminal, so it never enters a session:

   ```bash
   python3 bin/box_token.py set <org>
   python3 bin/box_token.py check <org>
   ```

3. List the organization in `services.gate.session_sandbox` in `instance.json`,
   then restart the front-end.
4. Run `python3 bin/doctor.py --area session-box`: it tries one boxed command
   that must work and one that must not.

To turn it off, empty the list and restart.

A boxed session cannot see other organizations' folders, read `.env` or key
files, use your SSH, git or `gh` login without an approved card, or reach
Docker, systemd, Windows programs or Windows drives (`/run` and `/mnt` are
empty). Claude Code transcripts and Engram's files are hidden too.

It does not close the network, and a repo's local MCP server runs outside it
(`bin/doctor.py --area repo-config` names them). A folder in no organization,
and the orchestrator's folder, are not boxed.

## Instance layout

| Path | Holds |
|---|---|
| `instance.json` | operator profile, orgs (IP class, account, knowledge roots), orchestrator, unit prefix, gate and swarm roles, instructions budget, CLIs scoped to orgs (`scoped_clis`) |
| `roster.json` | the only list of agents (tools, toolsets, engine skills), instance toolsets, the owner of every state file, and the provider approvals (`providers`, `provider_order`) |
| `grants.json` | write grants; changed only by `bin/grant.py` after your approval |
| `brief.json` | the brief's calendar, sources, and which agent reads each |
| `prompts/*.txt` | every prompt the engine sends (`$field` templates) |
| `deny-list.txt` | identifiers that must never appear in the engine: words, `re:` patterns, `cast:` entries allowed in the casts |
| `brief/preferences.md` | the brief's preferences, written by you |

Runtime state (sessions, spawned sessions, delegations, schedule, dev tasks,
health, ledgers, brief runs, knowledge proposals) is machine-local and lives
in `~/.local/state/retinue/`. An instance from before that change keeps it
in `shared-context/` until `python3 bin/migrate_state.py run` moves it (`plan`
first; stop the front-end; `rollback` undoes it); `bin/state_paths.py`
reads only the location the migration's marker names.

`instance.json` may name the OpenCode executable under `opencode.bin` (an
absolute path, `~` allowed). `null`, the example's value, uses the first
`opencode` on PATH; a path that is wrong is refused, never replaced by
another version from PATH. Delegation, session opening and the front-end's
wrapper all read it from there.

`instructions.max_bytes` is the byte budget of the orchestrator's flattened
instructions (`CLAUDE.md` with its imports). `null`, the example's value,
sets none. Over budget, `bin/agents_md.py CLAUDE.md --check --max-bytes N`
fails naming the size and the budget, and the doctor's instructions area
turns amber. Start it at the current size rounded up and lower it as rarely
used procedures move into cards: files read on demand, each named in the
core on one line as `card: <path>` (relative to the instance home) with its
trigger words. The doctor reports a named card that does not exist.

`publish` is optional and only matters when you publish a repo of your own
with `bin/publish.py`. `publish.allowed` lists the repo paths `publish export`
may export (`~` allowed); empty, the example's value, means none, so a
private repo is never exported by mistake. `publish.identity`
(`{"name": ..., "email": ...}`) is the author and committer of the single
public commit; export refuses without it, and its email must pass the
check's allow-list (a `noreply` address, `example.com`, or a GitHub
`users.noreply.github.com` address).

`bin/publish.py check <repo> [--casts]` scans the repo's tracked files
(binaries by their strings) and path names for your `deny-list.txt` entries
(words, `re:` patterns, `cast:` entries allowed in a casts repo), home
paths, emails and IPv4 addresses outside loopback and the documentation
ranges. `bin/publish.py export <repo> <dest>` copies the tracked tree into
an empty folder, checks it, and makes one commit only when it is clean. It
never pushes.

## Repository layout

| Path | Holds |
|---|---|
| `bin/` | the engine's scripts (`delegate.py`, `spawn.py`, `schedule.py`, `devtask.py`, `recruit.py`, `doctor.py`, ...); `bin/cards/` are procedures read on demand |
| `gate/` | the gate's hooks and `settings.example.json`; `gate/opencode/` is the OpenCode plugin |
| `hooks/` | session hooks (persona, session context) |
| `opencode/` | OpenCode-side tools for the engine (knowledge, mailbox, spawn, persona) |
| `roles/` | one folder per engine role |
| `skills/` | engine skills, linked into agent repos by `bin/link_skills.py` |
| `toolsets.json` | named tool bundles agents can list |
| `instance.example/` | a complete example instance to copy |
| `docs/` | the `agent.json` manifest reference and the sandbox probe |
| `tests/` | the Python test suite; `tests/gate/` covers the gate's hooks |
| `openspec/` | specs and change proposals |
| `gate.pin.json` | the pinned `retinue-gate` version and commit |
| `CHANGELOG.md` | notable changes |

## Developing the engine

```bash
make install   # uv sync
make test      # uv run pytest -q
make lint      # ruff check .
make test-plugin   # bun test of the plugins; fails when bun is absent
```

### Branches and contributing

Work happens on `dev`. Promotion is a local no-ff merge `dev` to `stage`
to `prod`. Changes that alter behaviour start
as an OpenSpec change under `openspec/changes/`. Keep personal and company
names out of the engine: `bin/publish.py check` and `test_no_leak.py` scan
for them. Record notable changes in `CHANGELOG.md`.

Tests run against `instance.example/`. Two checks also read **your**
instance, through the pointer, and skip when there is none:

- `test_no_leak.py` fails if any identifier from your `deny-list.txt`
  appears anywhere in this repo, so personal or company names can't slip
  into the engine.
- `test_golden.py` compares every operator-visible render (prompts, session
  titles, unit files) against goldens kept in your instance. Use it for
  refactors that must change nothing you see.
- `tests/gate/test_gate_golden.py` does the same for every message the
  gate's hooks show.

## Security notes

- The engine runs on a Claude subscription login and refuses to delegate
  when an API key or base URL variable is set.
- Secrets never belong in a session: the gate denies tool calls that name
  secret paths, and provider keys go through `opencode auth login`, never an
  environment variable.
- External writes (pushes, mail, MCP writes, ticket transitions) are drafts
  until your own `approve <id>`. Nothing an agent says counts as approval.
- The gate is a pattern matcher, not a sandbox; see [Known gaps](#known-gaps).
- An organization the instance does not mark `public` is private; the
  engine never copies a company repo's content.

## Known gaps

- **The gate matches patterns; it is not a sandbox.** A command that
  builds a secret path or a push at runtime gets past it, and writes made
  inside an interpreter (`python3 script.py`) aren't seen by the
  write-grants hook. The engine's own scripts check grants themselves,
  and the doctor flags an agent that holds a grant together with an
  interpreter. Claude Code's Bash sandbox would close this, but
  LibreOffice can't run inside it: see
  [docs/sandbox-probe.md](docs/sandbox-probe.md).
- **No attachments on drafts yet.** The mail connectors can't attach large
  files, so a skill that drafts mail lists the files to attach by hand. A
  stdlib mail helper is planned.
- **One harness.** Every agent runs on OpenCode under the gate, routed by
  the org's provider order; a record naming `harness: claude` is refused.
- **OpenCode runs ungated if the plugin fails to load.** Nothing in the
  engine proves the plugin is live on an install yet.
- **systemd only.** launchd and Windows are not supported.
- **Personas reach a session only through the gate's settings.** The
  SessionStart hook `hooks/persona.py` ships in `gate/settings.example.json`;
  a repo without it runs with no persona (doctor's `cast` area flags it).

## Credits

Splitting a harness's headless runs from its long-lived sessions, and
describing each harness as data, follow the ideas in
[gastown](https://github.com/gastownhall/gastown) (MIT). No code is copied.

## The name

Every identifier that carries the product's name (units, env variables,
plugin tool ids, the config/state/data folders) is built from
`bin/product.py`, with `gate/opencode/product.ts` as the plugin's twin. A
machine set up under an earlier name moves with
`python3 bin/migrate_name.py plan --from <old>`, then `apply`; `reverse`
undoes it from the saved plan. It stops and restarts the units, so run it
from a plain terminal.

## License

[Apache-2.0](LICENSE). The casts are a separate repo under CC BY-SA 4.0.
