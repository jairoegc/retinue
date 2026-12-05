# Design

## Context

- `swarm.py` runs one bulk task over files the operator supplies, in an
  isolated temp folder, on the first allowed provider. It has no web access
  and no fan-out of its own.
- Delegation already picks a provider per run from the roster's order, each
  provider's approved data classes and its availability, and logs
  `provider/tier/model`.
- The gate runs under Copilot as well as Claude (its spec names Copilot's
  `path` argument), so the swarm's old "hooks do not run in Copilot" comment
  is stale.
- Copilot credits are one pool: the swarm ledger counts only its own use.

## Goals / Non-Goals

**Goals:**
- Breadth research with many scouts that do not collide.
- A checked, sourced table; overlap kept as a confidence signal.
- The operator approves the plan and sees the cost before spending.

**Non-Goals:**
- No change to the swarm's `summarize` and `extract` classes.
- No new provider, and no change to approvals or data classes.
- No live scraping of sites that forbid it; scouts use fetch only. OpenCode's
  own web search needs a provider choice that a headless run cannot answer, so
  the engine turns it off (`opencode.websearch` opts in) and a scout searches
  by fetching a search page.
- No PDF layout in the scout agent.

## Decisions

1. **Split before fan-out.** Collision comes from identical prompts, so a
   smart-tier planner makes disjoint angles, each with a "do not cover" list.
   Alternative: identical scouts and a merge. Rejected: wastes the credits it
   saves.
2. **Merge and dedupe in code.** Normalized domain plus name; counting and
   comparison belong to code, as for the swarm's local model. Overlap becomes
   `seen_by`.
3. **Verifier keeps rows.** Scouts hallucinate sources. Marking rows
   keeps the operator's judgement in the loop instead of a model deleting
   rows. A real run showed that "could not fetch" (blocked or JavaScript-only
   pages) and "page loaded but does not name the entity" are different
   findings, so the statuses are `verified`, `unsupported`, `unreachable` and
   `unchecked`, and the counts are printed.
4. **Two operator checks.** The plan (angles) first, then the preview (provider
   split, credits). The first prevents a bad split, the second a surprise bill.
5. **Per-provider concurrency, first allowed provider per scout.** A small
   local model takes 1 or 2 at once; overflow goes down the roster's order,
   Claude last. The caps are config under the instance's roster, in an
   optional `scout` block: `providers.<name>.{cap,model,credits}`,
   `max_scouts`, `max_credits`, `default_count`. Copilot is credit-billed, so
   the preview warns when its `credits` value is missing.
6. **Repo questions go through a neutral description.** One reduction step on
   an approved provider; scouts never see the repo. Alternative: show scouts
   the repo on approved providers only. Rejected: it shrinks the pool and
   still risks leaking names into search queries.
7. **A separate `scout` agent, not a skill.** It has its own toolset (web
   fetch and search, write only to a scratch folder) and its own data rule,
   written once. The orchestrator delegates to it like any agent; results are
   drafts. `docs` makes the PDF so templates live in one place.
8. **State in a run folder.** Plan, findings per angle, merged table and
   status per scout are files in the run's folder, so a stopped run resumes
   and nothing depends on one long process.

## Risks / Trade-offs

- **Cost with dozens of scouts.** Mitigated by the preview, hard caps and the
  stop-and-report rule; first runs use small counts.
- **Provider rate limits.** The per-provider cap and fall-through contain it;
  a throttled provider is skipped like an unavailable one.
- **Search quality varies by provider.** The provider split in the preview and
  the per-row `seen_by` show where a result is thin; the verifier catches bad
  sources, not missing ones.
- **Repo reduction could leak a name.** It runs on an org-approved provider
  and a check rejects a description containing the repo's name or paths; the
  operator sees the description in the plan.
- **Plan pause slows runs.** Accepted: a bad split costs more than a minute.
