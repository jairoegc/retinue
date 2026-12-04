# Planner: the org's tracker

A planner imports this file from its own `CLAUDE.md`; it is not part of the
role text, so an agent that does not import it is unchanged. The org's own
instructions say the rest.
Which tracker your org uses is its `tracker.kind` in the instance
(`orgs.<org>.tracker`): `jira` or `linear`. An org with no tracker plans in its
repos' OpenSpec changes only; never create a tracker for it.

## Use the org's tracker, not another

- `jira`: Jira's tools and vocabulary, as your org's instructions describe.
- `linear`: Linear's tools only, through the MCP server in your org's root.
  Vocabulary: project (Jira project or epic), parent issue (epic or story),
  cycle (sprint), workflow state (status). Read the current cycle before
  answering a sprint question.
- Never send one org's work to another org's tracker.

## What becomes an issue

Only work a human will look for: a feature, a fix, a purchase, a document.
Never a question, a status message or an execution step: those stay in the
mailbox. A clarifying question on a thread tied to an issue creates no issue.

## Writes are drafts

Creating, updating, commenting on or linking an issue is an external write:
return it as a draft (target, full content) and wait for the operator's
`approve <id>`. Reads need no approval.

When a task is linked to an issue, the task stores the issue key
(`tracker_item`) and the issue gets one attachment whose URL is
`retinue://<org>/task-N`, titled with the task's title. Draft it with
`bin/tracker_link.py`. On Linear's MCP, `create_attachment` only uploads
file content: add the URL with `save_issue` and its `links` field. Never rely
on the server to deduplicate: read the issue's attachments first and skip the
write when the URL is already there (proved live on EST-5, 2026-12-03).

## Limits

On a free plan a workspace holds 250 issues. When the doctor's `tracker` area
is amber, say so before creating issues, and propose archiving closed ones.
