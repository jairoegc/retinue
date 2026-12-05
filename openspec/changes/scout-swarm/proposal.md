# Proposal

## Why

The swarm sits unused: it summarizes or extracts files the operator hands it,
and most research questions come with no files ("find all robot providers",
"survey the state of the art", "find repos like this one"). Those need
breadth: many scouts, each on its own angle, merged into one checked table.
Nothing in the engine does that today, and a naive fan-out sends every scout
the same prompt, so they collide and return the same results.

## What Changes

- A `scout` pipeline: **plan, approve, scout, merge, verify, render**.
  - The planner (smart tier) splits a question into disjoint angles, each with
    a "do not cover" list, and proposes the scout count.
  - The operator approves, trims or extends the angle list before any scout
    runs.
  - Scouts (fast tier, parallel) each take one angle and return JSON findings
    only: name, URL, claim, evidence URL, angle.
  - Merge is code: dedupe by normalized domain and name; the number of scouts
    that found a row is its confidence.
  - Verify samples rows and fetches their evidence; a row whose evidence does
    not support the claim is marked `unverified`, never deleted.
  - Render writes a table (Markdown, CSV or workbook); a PDF goes to the
    `docs` agent on the company template, as a draft.
- Each scout is routed one at a time by the existing provider walk (first
  allowed and available provider, Claude subscription last), with a
  per-provider concurrency cap so a small local model is not flooded. The run
  preview shows the provider split and the credit cost before it starts.
- Org-repo questions ("something similar to X in our repos") reduce the repo
  to a neutral description first, on a provider approved for that org's data;
  scouts see only that description.
- A `scout` agent and a `scout.py` runner. The swarm's `summarize` and
  `extract` classes are unchanged. The stale "gate does not run inside
  Copilot" comment in `swarm.py` is corrected.

## Capabilities

### New Capabilities
- `scout-research`: the plan-approve-scout-merge-verify-render pipeline, its
  data rules, provider routing and budget caps.

### Modified Capabilities

## Impact

- New: `bin/scout.py`, a `scout` agent definition and toolset, tests and
  fixtures.
- Touches the swarm repo's comment only; no change to its task classes.
- Spends provider credits (Copilot's monthly pool is shared with the swarm's
  ledger) and, as the last fallback, the Claude subscription.
- `docs@agents` receives a table and summary to lay out; it returns a draft.
