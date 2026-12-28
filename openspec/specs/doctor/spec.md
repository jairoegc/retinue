# doctor Specification

## Purpose
The doctor's check of the retinue setup: a passive, no-cost pass over each
area, with a traffic-light result per area and per agent, plus a deep check
that spends usage only on request. The doctor diagnoses and never acts; only
the orchestrator runs fixes.

## Requirements

### Requirement: The passive check covers every area for free
`doctor.py` SHALL check every area named in the scenario below without
spending any model usage and without changing anything, and SHALL report one
traffic light per area.

#### Scenario: Areas checked
- **WHEN** the passive check runs
- **THEN** it checks each area as its bullet states:
  - **instance:** the pointer resolves, the instance loads, every
    prompt it names exists, and the instance's `bin` link and every gated
    repo's hook files resolve
  - **instructions:** the external-import approval is set for the instance
    project
  - **gate:** every delegable agent has the engine's gate plugin directory,
    and every recruited developer's repo has the gate's hooks for Copilot
    dev tasks
  - **harness:** no roster agent names `harness: claude`
  - **phone:** the OpenCode server unit is active, no Claude Remote Control
    unit is enabled, and lingering is enabled
  - **schedule:** timers and `schedule.json` agree in both directions
  - **dev tasks:** every open dev task's worktree exists and its session is
    known
  - **agents:** no agent has three or more consecutive failed delegations,
    and no scheduled check has three or more consecutive UNREADABLE
    outcomes
  - **environment:** no provider variable is set in the systemd user
    environment
  - **accounts:** each Claude config directory the login wrapper can choose
    is logged in, and no two agents share an account
  - **cast:** the cast folder exists, and each persona role has its file
  - **grants:** every grant names a known agent and a path that still exists
  - **knowledge:** each organization's knowledge root exists and is readable,
    and its proposals folder is writable
  - **learn:** each agent's skill links resolve, and its learned notes are
    imported and reviewed in time
  - **logs:** no run row names a non-roster agent without its org's persona
    titles
  - **mailbox:** the mailbox is readable, no thread is past its deadline, and
    no message has waited undelivered for a day
  - **opencode:** each OpenCode agent meets the scenarios below
  - **pets:** the pulse unit is active, answers, reads OpenCode, and stays
    within its CPU budget
  - **providers:** each provider a tier names maps to an OpenCode provider,
    and no agent names a tool its harness cannot reach
  - **skills:** each agent's engine skills are linked
  - **specs:** no main spec names a persona; the role id is written instead

#### Scenario: Dead Remote Control unit
- **WHEN** a `claude-rc-*` Remote Control unit is still enabled, running or not
- **THEN** the phone area is red, naming the unit, with disabling it as the fix

#### Scenario: OpenCode agent without hooks
- **WHEN** a delegable agent runs on the OpenCode harness and its repo has no
  Claude hooks
- **THEN** the gate area is green for it, because the plugin, not the hooks,
  gates that harness

#### Scenario: Import approval missing
- **WHEN** the instance project has not approved external imports
- **THEN** the instructions area is red, with the fix "start `claude` in
  the instance repo once and approve the import"

#### Scenario: Connector silently broken
- **WHEN** an agent's last three delegations failed
- **THEN** the agents area is amber for that agent, naming the last error
  subtype

### Requirement: The deep check exercises the setup, on request only
`doctor.py --deep` SHALL also:
- fire a synthetic secret-path event through each gated repo's own hook
  configuration, and expect a deny
- render every prompt template with placeholder fields
- compare every installed unit file with the engine's render of it
- delegate a one-word PONG to each delegable agent

It SHALL NOT call any external connector.

#### Scenario: Gate silently missing in one repo
- **WHEN** one repo's settings name hook files that don't exist
- **THEN** the deep gate check for that repo is red, naming the file

#### Scenario: Deep run cost
- **WHEN** the operator runs `--deep`
- **THEN** usage is spent only on the PONG delegations

### Requirement: Results are a traffic light per area and per agent
Every result SHALL be green, amber or red, with one line of evidence and,
unless green, one fix line marked safe or not safe. `doctor.py` SHALL
print a readable report, emit the same data as JSON with `--json`, write
it to `shared-context/health.json`, and exit 0 when everything is green,
1 when anything is amber, and 2 when anything is red.

#### Scenario: Script consumer
- **WHEN** another tool runs `doctor.py --json`
- **THEN** it can read every area's and every agent's status and fix
  without parsing text

### Requirement: Doctor runs when asked or around setup changes
Doctor SHALL run only when the operator or the orchestrator asks, or as a
scoped check after a script that changes the setup:
- `recruit.py` checks the new agent
- `devtask.py start` checks the agent and its task
- `schedule.py add` checks the schedule area

Doctor SHALL NOT run on a schedule of its own.

#### Scenario: Recruit leaves a broken gate
- **WHEN** `recruit.py` finishes but the repo's gate doesn't resolve
- **THEN** its scoped check reports red, and the script exits non-zero

### Requirement: The doctor agent diagnoses and never acts
The roster's `doctor` agent SHALL be read-only. Its only permitted shell
command is `doctor.py`. It SHALL explain the report and propose fixes,
and SHALL NOT run any fix.

#### Scenario: Asked to fix
- **WHEN** someone asks the doctor agent to restart a unit
- **THEN** it explains the fix and leaves running it to the orchestrator

### Requirement: Only the orchestrator runs fixes, and asks unless safe
The orchestrator SHALL be the only one that runs a doctor fix. A fix
marked safe SHALL be run without asking and reported afterwards. Safe
means local, idempotent and reversible, touching no approval,
credential, company file or tracked file. Every other fix SHALL be shown
to the operator and run only after their yes.

#### Scenario: Unit restart
- **WHEN** the report's only red item is a stopped OpenCode server unit
- **THEN** the orchestrator restarts it and tells the operator what it did

#### Scenario: Connector re-authorisation
- **WHEN** a fix requires re-authorising a connector
- **THEN** the orchestrator shows the steps and does nothing itself

### Requirement: The passive check covers the cast
`doctor.py` SHALL check the cast in a `cast` area, at no model cost:
- **red:** the cast path is missing, a roster role (other than
  `developer`) has no card, or a card fails to load
- **amber:** a gated settings file lacks the SessionStart persona entry
- **green:** otherwise
- with no `cast` set, the area SHALL report `no cast` and stay green

#### Scenario: Card missing for a role
- **WHEN** the roster has a `doctor` agent and the cast has no
  `doctor.md`
- **THEN** the cast area is red, naming the cast and the role

#### Scenario: Repo without the persona hook
- **WHEN** a gated repo's settings have the PreToolUse hooks but no
  SessionStart persona entry
- **THEN** the cast area is amber for that repo, with the settings entry
  to add as its fix

### Requirement: The passive check covers the pets pulse
`doctor.py` SHALL check the pulse, at no model cost, in a `pets` area:
- **green:** unit active, `/health` answers, last OpenCode read fine (or
  no server yet); the line names the contract version
- **amber, restart as safe fix:** unit installed but inactive
- **amber:** last OpenCode read failed, naming the reason
- **amber, restart as safe fix:** no contract version on `/health` (a
  pulse older than the engine on disk)
- **green, `pets not installed`:** no unit installed

#### Scenario: Pulse stopped
- **WHEN** `retinue-pulse.service` is inactive
- **THEN** the pets area is amber, with the fix `systemctl --user restart
  retinue-pulse.service` marked safe

#### Scenario: Source broken
- **WHEN** the pulse is active and reports a failed OpenCode read
- **THEN** the pets area is amber and names the reason without reading the
  env file

#### Scenario: Healthy pulse names its version
- **WHEN** the pulse is active, healthy and publishes version 1
- **THEN** the pets area is green and its line says contract version 1

#### Scenario: Stale pulse process
- **WHEN** the engine was updated but the running pulse predates the version
  field
- **THEN** the pets area is amber, with the restart marked safe

#### Scenario: No overlay repo on this machine
- **WHEN** the pulse is healthy and the overlay repo is not checked out
- **THEN** the pets area is green; the overlay's absence is not reported

### Requirement: The doctor judges the pulse, not the overlay
The doctor SHALL NOT look for the overlay, its repo or its Windows build
folder. It judges the pulse only.

#### Scenario: Overlay repo not checked out
- **WHEN** the pulse answers with a contract version and no overlay repo
  exists beside the engine
- **THEN** the `pets` area is green

### Requirement: The passive check covers learning
`doctor.py` SHALL check, at no model cost, in a `learn` area, that each
retinue repo:
- links `.claude/skills/learn` to the engine's skill
- imports `LEARNED.md` from its `CLAUDE.md`

Results:
- **red:** a broken skill link
- **amber:** a missing import, a `LEARNED.md` over 40 lines, or a
  `learn-*` branch unreviewed for more than 14 days
- **green:** otherwise

#### Scenario: Learned file that nobody loads
- **WHEN** the gate repo has a `LEARNED.md` but its `CLAUDE.md` doesn't
  import it
- **THEN** the learn area is amber for the gate, with the import line as
  its fix

#### Scenario: Forgotten learn branch
- **WHEN** `learn-20261001` in the instance hasn't been reviewed for 20
  days
- **THEN** the learn area is amber, with the fix "review learnings"

### Requirement: The passive check covers the Claude accounts
Doctor SHALL check that each configured Claude config directory exists and
is logged in, and report the account each one runs on. A directory logged
in on the account of another directory SHALL be red.

#### Scenario: Both logins good
- **WHEN** the default and `~/.claude-corp` are logged in on different accounts
- **THEN** the area is green and names both accounts

#### Scenario: Swap not finished
- **WHEN** both directories are logged in on the same account
- **THEN** the area is red and says which two

### Requirement: The passive check covers provider approvals
Doctor SHALL check the roster's provider records against the provider
policy and report them as the area `providers`: green with a short summary
when there is no problem, red with one line per problem otherwise.

#### Scenario: Roster follows the policy
- **WHEN** every provider record, the priority and every agent's provider follow the policy
- **THEN** the area is green and names the providers and the priority

#### Scenario: Agent without an approval
- **WHEN** an agent's provider has no approval for the agent's org
- **THEN** the area is red and names the agent, the provider and the org

### Requirement: The passive check covers the OpenCode server
The doctor SHALL report one `opencode` area that fails on: the unit missing,
disabled or inactive; a health task whose last record says the server did not
answer; an enabled `claude-rc-*` unit; and a Tailscale address that no longer
matches the one in the unit. It SHALL NOT read the account folder, the password
or call the authenticated API.

#### Scenario: Server down
- **WHEN** the unit is inactive
- **THEN** the area is red and names `systemctl --user status retinue-opencode`

#### Scenario: Session missing
- **WHEN** the server answers and no orchestrator session is open
- **THEN** the area stays green

#### Scenario: Health record failed
- **WHEN** the health task's last record says the server did not answer
- **THEN** the area is amber and names the server unit's log

#### Scenario: Stale address
- **WHEN** the Tailscale IPv4 differs from the unit's hostname
- **THEN** the area is red and names `oc_service.py install`

#### Scenario: Password never read
- **WHEN** the check runs
- **THEN** it reads the unit text, the unauthenticated health answer and the
  health task's state file, and never the env file

### Requirement: The OpenCode area reports the binary the engine resolves
The area SHALL report the OpenCode binary the engine resolves for shell
entry points (the instance's `opencode.bin`, else PATH): green naming the
path when it resolves, red when nothing resolves or the configured path is
missing, and amber when it differs from the binary the installed unit runs.

#### Scenario: Binary resolved
- **WHEN** the engine resolves the OpenCode binary
- **THEN** the area has a green line naming the resolved path

#### Scenario: No binary for shell entry points
- **WHEN** `opencode.bin` is unset and `opencode` is not on PATH, while the
  unit runs from an absolute path
- **THEN** the area is red and names setting `opencode.bin` in
  `instance.json` to the unit's binary

#### Scenario: Shell and server disagree
- **WHEN** the resolved binary differs from the binary in the unit's command
  line
- **THEN** the area is amber and names both paths

### Requirement: The passive check covers agent mail
`doctor.py` SHALL check the agent mailbox, at no model cost, in a `mailbox`
area:
- **red:** the mailbox store exists but cannot be read, with moving it
  aside as the fix
- **amber:** any of these, naming the ids:
  - a thread is open past its deadline
  - a message has gone undelivered for more than a day
  - a session opened for mail has been idle for more than a day, with the
    close command as the fix
  - a session for mail could not be opened, with the refusal

#### Scenario: Overdue thread
- **WHEN** thread `t-4` is open past its deadline
- **THEN** the mailbox area is amber, names `t-4`, and gives the command to
  show it

#### Scenario: Unreadable store
- **WHEN** the mailbox file is corrupt
- **THEN** the mailbox area is red, with the fix to move the file aside

#### Scenario: Idle mail session
- **WHEN** a session titled `bridge-service@acme: mail t-12` was
  opened for mail and has been idle for 30 hours
- **THEN** the mailbox area is amber, names the session, and gives
  `bin/spawn.py close <id>` as the fix, which is not run

#### Scenario: Nothing overdue
- **WHEN** there is no mailbox yet, or a readable one with nothing overdue
- **THEN** the mailbox area is **green**, giving the count of open threads

#### Scenario: The check changes nothing
- **WHEN** the check runs
- **THEN** it SHALL NOT mark a message read or delivered, and SHALL NOT close
  a session

### Requirement: The passive check covers write grants
`doctor.py` SHALL check every write grant, at no model cost, in a `grants`
area:
- **red:** the grants file cannot be loaded
- **amber:** a grant names an agent the roster lacks, or a path that no
  longer exists, with removal as the fix and a note that removal needs
  approval
- **amber:** the agent of a grant has an interpreter-wide shell tool, and
  the operator has not accepted that risk in writing on the grant
- **green:** otherwise, including when there are no grants

#### Scenario: Grant outlives its folder
- **WHEN** a grant's folder has been deleted
- **THEN** the grants area is amber for that agent, naming the grant id

#### Scenario: Interpreter risk accepted
- **WHEN** a grant's agent may run any `python3` command and the grant
  records the operator's acceptance
- **THEN** the grants area is green for it and quotes the acceptance

### Requirement: The passive check keeps persona names out of specifications
`doctor.py` SHALL check, at no model cost, in a `specs` area, that no main
specification in the instance names a persona. The names to look for are
the card names of the active cast and every roster `persona` value,
excluding any name that is also a role id. Matching SHALL be whole-word
and case-insensitive. The area SHALL be red on a match, naming the file,
the line and the role id to use instead. With no cast set, it SHALL check
only the roster's persona values.

#### Scenario: Persona slips back in
- **WHEN** a spec line says the gate's persona reviews a draft
- **THEN** the specs area is red, naming the file, the line and `gate`

#### Scenario: Cast name equal to a role
- **WHEN** the active cast names its planner card `Planner`
- **THEN** the word "planner" in a spec is not reported

#### Scenario: Clean specs
- **WHEN** no main spec names a persona
- **THEN** the specs area is green

### Requirement: The passive check covers run-log identity
The doctor SHALL report one `logs` area over this month and the last of the
spend ledger and the delegation log, and over the registry. It SHALL be red
for a row whose agent is no roster id under an org without
`persona_titles: true`, and amber for such a row under an org that opted in,
for unattributed spend, for a registry line with no agent, and for an unsplit
legacy file. It SHALL print only agent fields, counts and file names, and
SHALL change nothing.

#### Scenario: A persona label under a company org
- **WHEN** a ledger row this month has an org without `persona_titles` and an
  agent that is no roster id
- **THEN** the area is red, gives the count per agent field, and names
  `migrations/log_ids.py plan`

#### Scenario: Unattributed spend
- **WHEN** this month has unattributed rows
- **THEN** the area is amber with their count and summed cost per org

#### Scenario: Clean logs
- **WHEN** every row names a roster id and no legacy file remains
- **THEN** the area is green

#### Scenario: Nothing leaks
- **WHEN** the check runs
- **THEN** its output holds agent fields, counts and file names only, and no
  prompt, title, session id or cost per row

### Requirement: The passive check covers packs
The passive check SHALL have a `packs` area. It SHALL report red a listed
pack whose folder is missing, whose manifest is unreadable or invalid, or
whose engine range excludes the running engine; and amber an override in
`instance.json` that shadows nothing. With no `packs` key the area SHALL
be green with "no packs". The green line SHALL name each pack, its
visibility and what it offers.

#### Scenario: Healthy packs
- **WHEN** `packs` lists two valid packs
- **THEN** the area is green, naming each pack, `public` or `private`,
  and its roles and skills

#### Scenario: Stale override
- **WHEN** `overrides` lists `skill:expenses` and only one source offers
  that skill
- **THEN** the area is amber, with the fix "remove `skill:expenses` from
  `overrides`" marked not safe, because it edits the instance

#### Scenario: Pack folder gone
- **WHEN** a listed pack's folder does not exist
- **THEN** the area is red, naming the path

### Requirement: Role text checks follow the role's source
The role-text import check SHALL take a role's `role.md` from the source
the catalog chose: the instance, a pack or the engine. An agent whose
`CLAUDE.md` still imports another source's copy SHALL be reported red,
with the import line to use.

#### Scenario: Import still on the engine copy
- **WHEN** the `fleet` role comes from a pack and the fleet agent's
  `CLAUDE.md` imports the engine's `roles/fleet/role.md`
- **THEN** the doctor reports it red, giving the pack's `role.md` import
  line

### Requirement: The doctor checks the front-end
When the instance names a front-end, the doctor SHALL report a `front-end`
area: the service is active; the installed version matches the pin; the
managed policy is present with telemetry and Connect off; the OpenCode
provider points at the gated server; the gate covers the front-end's
stores; and how many session opens fell back to the server in the last
seven days. With no front-end named, the area SHALL say so and stay green.

#### Scenario: Healthy
- **WHEN** every check passes and nothing fell back this week
- **THEN** the area is green

#### Scenario: Fallbacks
- **WHEN** session opens fell back to the server this week
- **THEN** the area is amber and names the count and the last reason

#### Scenario: Ungated threads possible
- **WHEN** the provider runs a managed local server, or the gate does not
  cover the front-end's stores
- **THEN** the area is red

### Requirement: The doctor refuses the Claude harness
The passive check SHALL report red, per agent, any roster record that names
`harness: claude`. The fix SHALL be the roster edit that moves the agent to
`opencode`, and SHALL NOT be marked safe.

#### Scenario: Record left on Claude
- **WHEN** an agent's record names `harness: claude`
- **THEN** the harness area is red for that agent, with the roster edit as a fix
  the operator approves

### Requirement: The doctor reads release.json
In the instance area the doctor SHALL report the instance's
`release.json`: red when it is not valid, naming the file and saying the
gate falls back to the folder beside the engine; per adopted product,
green when `<opt>/<product>/current` points at the adopted version, red
when it points elsewhere or at nothing, with the adopt command as the fix,
and amber when the product runs from a `dev` checkout, with the command
that ends it. With no `release.json` it SHALL say nothing.

#### Scenario: Current moved by hand
- **WHEN** `release.json` adopts pets 0.1.0 and `current` points at 0.0.9
- **THEN** the doctor is red for pets, with `adopt.py pets 0.1.0` as the fix

#### Scenario: A checkout on purpose
- **WHEN** the cast's entry names a `dev` checkout
- **THEN** the doctor is amber for the cast, with `adopt.py cast --no-dev`
  as the fix

### Requirement: The doctor finds an adopted product still run from its checkout
For each product `release.json` adopts with no `dev` checkout, the doctor
SHALL be red when anything still resolves into that product's source
checkout, listing what. The fix SHALL name the install to point them at,
and the `--dev` command for running the checkout on purpose.

#### Scenario: Units not re-rendered after the switch
- **WHEN** the engine is adopted and `retinue-spend.service` still runs a
  script from the engine checkout
- **THEN** the doctor is red for the engine and names that unit

#### Scenario: A unit of another program
- **WHEN** a unit that is not one of the product's names the checkout
- **THEN** the doctor ignores it

### Requirement: What the doctor checks for a product's checkout
The doctor SHALL look at the product's systemd units, the instance's `bin`
link, the instance's and agents' skill links and `@` imports,
instance.json's `cast`, the gate folder the engine uses, and the engine the
doctor itself runs from.

#### Scenario: A cast still read from its checkout
- **WHEN** the cast is adopted and instance.json's `cast` names the cast
  checkout
- **THEN** the doctor is red for the cast and names instance.json

### Requirement: A dev checkout is reported once
With a product's `dev` checkout set, the amber release row SHALL be the
only report about it.

#### Scenario: Running the checkout on purpose
- **WHEN** the engine's entry names a `dev` checkout and units point into it
- **THEN** the doctor shows only the amber release row
