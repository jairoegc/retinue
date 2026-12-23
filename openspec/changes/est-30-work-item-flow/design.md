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
  "artifacts": {"<repo>": "package"},
  "docs": {"kind": "confluence", "location": "<space key>"},
  "guide": "<path of the org's own guide, optional>"
}
```

The integration branch stays in `base_branch`; it is not repeated here. A
repo without one of the release branches skips it. `artifacts` names the repos
whose release must also carry a `package` or a `binary`.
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
integration branch, merged to each release branch, inside a semver tag.
Whether a PR is open, and whether an artifact was published, is not in git:
the caller passes it, or the line says "not checked". When the caller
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

The change is archived on the feature branch as the last commit of the PR,
after its QA passes and before the merge. The main specs therefore change in the same PR as the code. Two
open branches that touch the same spec will conflict; that is resolved like
any merge conflict.

### D7. A failure in `stage`

The branch is already merged and its change archived. The item goes back to
refactor, and the fix is a new branch from the integration branch with the
same key and another slug. It gets a new change only when behaviour changes.

### D8. Tag and artifact come before production

The final tag goes on the commit of `stage` that passed the integration QA, and
the package or binary is built from it. The PR to production only promotes it,
so the tracker rule "merged to production: done" is right without waiting for
anything else. That PR must be a merge commit: a squash would leave the tag
outside production's history.

The artifact stays unpublished (a draft or pre-release) until that merge, so
nobody installs a version that is not in production.

Candidates (`-rc.N`) are optional; a repo without artifacts can go straight to
the final tag.

### D9. A release lists its items

`workflow.py release` reads the keys from the commits since the last final
tag and prints them with the text for the PR to production
(`Fixes EST-30, EST-34`). Linear moves only the items a PR names. The version
number is the caller's choice; the tool only checks that it is semver and
higher than the last one.

## Risks

- [Linear moves an item to Done on a merge to `dev`] → the operator changes
  that automation by hand (task 4.1) before the flow is used there.
- [Old branches and changes have no key] → they show as "no item"; nothing
  is renamed automatically.
- [The guide and the rule block disagree] → the work org gets its
  `workflow` settings only after the guide is corrected, which is postponed.
