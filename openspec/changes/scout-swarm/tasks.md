# Tasks

## 1. Plan and approval

- [x] 1.1 Write the planner prompt and the plan file format (angles, briefs, do-not-cover lists, proposed count); verify with a fixture question that angles do not overlap.
- [x] 1.2 Store the plan as a draft and refuse to start scouts until it is approved; verify no scout runs and no credit is spent before approval.
- [x] 1.3 Support dropping, adding and recounting angles, then re-showing the plan; verify with tests for each edit.

## 2. Scouts and routing

- [x] 2.1 Define the scout findings schema and validate each answer against it; verify malformed output is recorded as a failure and not merged.
- [x] 2.2 Write `bin/scout.py` to run scouts in parallel with a per-provider concurrency cap and fall-through to the next allowed provider, the subscription last; verify with a fake provider set that a cap of 2 never exceeds 2 and overflow moves on.
- [x] 2.3 Add the preview (scout count, provider split, estimated credits) and the scout, token and credit caps with stop-and-report; verify a capped run stops and reports what it has.
- [x] 2.4 Count Copilot spend in the swarm's ledger; verify the ledger entry per run.

## 3. Merge, verify, render

- [x] 3.1 Merge findings by normalized domain and name, counting `seen_by`, in code with no model; verify two scouts on one domain give one row with count two.
- [x] 3.2 Add the verifier: fetch evidence for rows seen once and a random sample of the rest, mark `unsupported` or `unreachable`, never delete; verify with a fixture whose evidence does not match.
- [x] 3.3 Write the table as Markdown, CSV and workbook; verify the columns and the sources.
- [x] 3.4 Hand the table and a short summary to `docs@agents` for a PDF draft; verify the scout agent writes no template.

## 4. Data rules and agent

- [x] 4.1 Build the scout prompt from the question and angle only, and refuse any org content on a public question; verify the prompt holds nothing else.
- [x] 4.2 Add the repo-reduction step on an org-approved provider with a check that rejects the repo's name and paths; verify with a fixture repo.
- [x] 4.3 Add the `scout` agent, its toolset (fetch and search, scratch-folder writes only) and its roster entry; verify the doctor and the gate accept it.

## 5. Docs and release

- [x] 5.1 Correct the stale "gate does not run inside Copilot" comment in the swarm's `swarm.py`; verify the swarm tests still pass.
- [x] 5.2 Run one real question, "robot providers in Latin America", with a small count; verify the table, the provider split and the credit cost match the preview.
- [x] 5.3 Run `make test`, update the CHANGELOG, promote `dev` to `stage` to `prod` and push each repo alone.

## Follow-ups from the first real run

- [x] F.1 Scouts are fetch-only; the engine turns OpenCode web search off for headless runs.
- [x] F.2 Verifier statuses `unsupported` and `unreachable`, with printed counts.
- [x] F.3 Preview warns when a Copilot slot has no `credits`.
- [x] F.4 `edit --brief ID:text`.
- [x] F.5 Raw planner and scout answers are kept in the run folder on failure.
- [x] F.6 Specs and design updated for the roster `scout` block and fetch-only scouts.
