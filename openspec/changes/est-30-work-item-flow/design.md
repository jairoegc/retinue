# Design

## Context

`devtask.py` already creates a worktree and a branch from
`origin/<base_branch>`, with a branch name typed by the caller. An org
record already holds `base_branch` and `tracker` (kind, workspace, teams).
`hooks/session_context.py` already adds rules per org at session start.

## Decisions

### D1. Org settings live in `orgs.<org>.workflow`

```json
"workflow": {
  "stages": {"selected": "Selected for Development", "in_progress": "In Progress",
             "freeze": "FREEZE", "qa": "QA", "refactor": "REFACTOR",
             "ready": "READY TO RELEASE", "released": "Done"},
  "release_branches": ["stage", "prod"],
  "docs": {"kind": "confluence", "location": "<space key>"},
  "guide": "<path of the org's own guide, optional>"
}
```

The integration branch stays in `base_branch`; it is not repeated here.
`docs.kind` is `confluence` or `repo`, and `repo` takes a folder (default
`docs/`). An org without `workflow` works as today.

### D2. The key comes from the item, never from the tool

`workflow.py` checks the key's shape and, for Linear, that its prefix is one
of the org's teams. It cannot check that the item exists: there is no
tracker client, and Linear is reachable only through a session's MCP. The
rule block tells the agent to read the item first. Adding a client per
tracker was rejected: more code and credentials for a check the agent
already does.

### D3. Status compares facts, and the tracker's status is optional

`workflow.py status` derives a stage from git and OpenSpec alone: branch
present, tasks done, change archived on the branch, merged to the
integration branch, merged to the last release branch. When the caller
passes the tracker's status with `--status`, it also reports a mismatch.
Work without a key is listed as such, not refused.

### D4. Stage changes are suggestions

The tool prints what comes next. The agent drafts it and the operator
approves it. The tool itself writes only local branches, worktrees and
change folders.

### D5. The rule block is short

At most 1 KiB, built from D1. When the org names a `guide`, the block points
to it for detail instead of repeating it.

### D6. Archive inside the PR

The change is archived on the feature branch, after QA passes and before the
PR opens. The main specs therefore change in the same PR as the code. Two
open branches that touch the same spec will conflict; that is resolved like
any merge conflict.

## Risks

- [Linear moves an item to Done on a merge to `dev`] → the operator changes
  that automation by hand (task 4.1) before the flow is used there.
- [Old branches and changes have no key] → they show as "no item"; nothing
  is renamed automatically.
- [The guide and the rule block disagree] → the guide is corrected before
  the work org gets its `workflow` settings (task 4.3).
