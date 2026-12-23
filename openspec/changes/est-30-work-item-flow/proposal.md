# Proposal

Tracker: EST-30. Step 2 of the option A sequence, beside EST-11.

## Why

A piece of work leaves traces in four places: the tracker item, the git
branch, the OpenSpec change and the official docs. Nothing ties them
together, so finding the change behind a ticket, or the ticket behind a
branch, is manual work. One org has written practices for this; the other
orgs have none.

The operator approved one flow for every org on 2026-12-23, based on
that org's guides.

## What Changes

- **One key names everything.** With item `ABC-123` and slug `retry-sync`:
  - branch `feat-ABC-123-retry-sync` (uppercase: Jira links only that form);
  - change `abc-123-retry-sync` (lowercase: OpenSpec 1.14.3 refuses
    uppercase);
  - commit `ABC-123 feat(sync): message`.
- **One set of stages**, mapped by each org to its own tracker statuses:

  | Stage | Git | OpenSpec | Docs |
  |---|---|---|---|
  | selected | none | none | definition linked from the item |
  | in progress | branch from the integration branch | propose, apply | official docs read, linked in the proposal |
  | freeze | branch kept | change kept | reason in a comment |
  | QA | PR to the integration branch open; its review is the QA | tasks done; archived in the PR once QA passes | page draft linked in the PR |
  | refactor (QA failed) | same branch, same PR | tasks added | none |
  | ready to release | merged to the integration branch, waiting for a release | none | none |
  | released | its release is merged to production | none | page published after human review |

- **A release groups one or more items.** One PR takes them from the
  integration branch to `stage`, with the new version. The larger integration
  QA runs there on a candidate (`v1.4.0-rc.1`). When it passes, the final tag
  `v1.4.0` and its package or binary are made, before the PR to production.
  Merging that PR is what makes every item in it done.
- **QA is a loop.** A failed review sends the item to refactor and back to QA
  on the same PR, as many times as needed.
- **Each org declares its own values** in the instance: tracker statuses,
  release branches and where official docs live. An org without Confluence
  keeps them as Markdown in each repo's `docs/`.
- **`bin/workflow.py`** builds the names, starts the branch and the change,
  and lists open work with any mismatch.
- **`devtask.py start --item <KEY>`** uses the same names.
- **Agents get the flow as a short rule block** at session start, built from
  their org's settings.

## What Does Not Change

- Moving a ticket, opening a PR and publishing a page stay external writes
  that the operator approves.
- The engine gets no tracker client. The agent reads the item with the tools
  it has and passes the key and the status.
- An org with no tracker keeps branch and change, without a key.

## Capabilities

### New Capabilities
- `work-item-flow`: names, stages, org settings, status and mismatches.

### Modified Capabilities
- `dev-tasks`: a task may start from a work item.

## Impact

- New `bin/workflow.py`; `bin/devtask.py`, `bin/instance.py`,
  `hooks/session_context.py`, a doctor check, `instance.example`.
- Instance: `orgs.<org>.workflow` for each org (the operator's file).
- By hand, by the operator: the missing Linear states and the merge rules.
- That org's guide differs on two points (QA in the PR to `dev`, archive
  inside that PR). The operator postponed that edit on 2026-12-23.
- Not here: automatic deployment to edge devices. It gets its own item.
