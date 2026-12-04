# write-grants Specification

## Purpose
Decide where each gated agent may write outside its own repo, so new work
folders can be opened to an agent by the operator's approval instead of by
editing code or trusting a descriptive roster field.

## Requirements

### Requirement: A gated agent writes only in its home and its grants
A gated agent SHALL be allowed to write files inside its own home and under
the paths its grants cover. A write anywhere else SHALL be denied with a
draft id that the operator can approve for that one write in an
interactive session. This SHALL apply to the file-editing tools and to
shell commands whose write target can be determined. Existing protections
still apply inside a grant.

#### Scenario: Orchestrator is exempt
- **WHEN** the orchestrator, the operator's interactive console, edits an
  engine file outside its home
- **THEN** the write grants check doesn't apply

#### Scenario: Write inside a grant
- **WHEN** `admin@agents` holds a grant on the `Purchases/` folder and saves
  `Purchases/2026/October/Expense report October 2026.xlsx`
- **THEN** the write is allowed

#### Scenario: Write outside every grant
- **WHEN** `admin@agents` tries to write under `Contracts/`, which no grant
  covers
- **THEN** the write is denied with a draft id, and the reason names the
  path and says no grant covers it

#### Scenario: One-off approval
- **WHEN** the operator replies `approve <id>` in an interactive session
  and the agent retries the identical call
- **THEN** that one write goes through, and no grant is created

#### Scenario: Write in its own home
- **WHEN** `docs@agents` writes to its own `drafts/` folder
- **THEN** the write is allowed with no grant

### Requirement: A grant can be limited to one routine
A grant SHALL name an agent, a path and, optionally, one routine. A grant
limited to a routine SHALL apply only to that routine's runs.

#### Scenario: Same agent, different task
- **WHEN** `admin@agents` holds a `Purchases/` grant limited to the
  expense-report routine, and an ordinary delegation asks it to edit a file
  under `Purchases/`
- **THEN** the write is denied

### Requirement: Grants change only with the operator's approval
Adding or removing a grant SHALL require the operator's literal
`approve <id>` for that exact change. No agent SHALL be able to write the
grants record directly. Listing grants SHALL need no approval. A delegated
or routine run SHALL NOT be able to add or remove a grant.

#### Scenario: Orchestrator adds a grant
- **WHEN** the operator asks to give the admin write access to `Purchases/`
  for the expense-report routine
- **THEN** the orchestrator's call is blocked with a draft id, and the grant
  is recorded only after the operator replies `approve <id>` and the call is
  retried

#### Scenario: Direct edit of the grants record
- **WHEN** any agent tries to edit the grants record with a file tool
- **THEN** the edit is denied

#### Scenario: Path that doesn't exist
- **WHEN** a grant is requested for a path that doesn't exist
- **THEN** it is refused before any approval is asked

### Requirement: Grant paths are canonical
A grant's path and every write target SHALL be compared after resolving `~`,
relative segments and symlinks. A grant SHALL cover its folder and
everything below it, never a sibling that only shares a prefix.

#### Scenario: Prefix lookalike
- **WHEN** a grant covers `.../Purchases` and an agent writes to
  `.../Purchases-old/x.xlsx`
- **THEN** the write is denied

#### Scenario: Escaping with relative segments
- **WHEN** an agent writes to `.../Purchases/../Contracts/x.docx`
- **THEN** the write is denied

### Requirement: Grants reach the guards through the policy
Retinue SHALL write every active grant into the gate's policy, under the
granted agent's folder, with its path and routine limit, each time a grant
is added or removed. The write-scope guard SHALL read grants only from the
policy. A grant added but not yet in the policy SHALL NOT allow a write.

#### Scenario: Grant approved
- **WHEN** the operator approves a grant for `admin@agents` on a folder
- **THEN** the policy lists it under admin's folder, and admin's next
  write there passes

#### Scenario: Policy write failed
- **WHEN** a grant is approved but the policy cannot be written
- **THEN** the write is still refused, and doctor reports the stale policy

### Requirement: A session with no roster agent writes only in its own folder
A gated session whose folder names no roster agent SHALL write only inside
its own folder: the git work tree it runs in, or the folder itself outside
git. A write elsewhere SHALL be denied with a draft id the operator can
approve once. The home folder and the filesystem root SHALL count as no
own folder. The orchestrator SHALL stay exempt.

#### Scenario: Write inside its own repo
- **WHEN** a session in `~/repo/thirdparty/some-repo`, which is no roster
  agent, writes `src/app.py`
- **THEN** the write is allowed

#### Scenario: Write outside its own repo
- **WHEN** the same session writes `~/repo/agents/admin/notes.md`
- **THEN** the write is denied with a draft id naming the path

#### Scenario: Full access does not open the fence
- **WHEN** a front-end in Full access has answered OpenCode's folder ask and
  the session writes outside its folder
- **THEN** the gate still denies it with a draft id

#### Scenario: A worktree
- **WHEN** a session runs in a linked git worktree outside every roster home
  and writes inside that worktree
- **THEN** the write is allowed; a write in the main checkout is denied

#### Scenario: Home folder
- **WHEN** a session opened in `~` writes `~/notes.txt`
- **THEN** the write is denied with a draft id

#### Scenario: Hidden target
- **WHEN** such a session runs a shell write whose target cannot be read
- **THEN** it is denied, as for a roster agent
