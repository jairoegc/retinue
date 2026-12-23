# Proposal

Tracker: EST-33. Step 6 of the option A sequence; needs EST-6. Replaces the
instance's `agent-memory` draft, whose Engram store, gate entry and doctor
area are already built and stay.

## Why

Every memory we have waits for an agent to remember to save. Engram held 38
notes on 2026-12-14, the knowledge contract has never had a proposal, and
`LEARNED.md` has 21 lines. What is missing is the trigger, not the store.

The operator wants learning and review to be automatic, to cover past
sessions, and to spend no plan tokens.

## What the spikes showed (2026-12-23)

- The local model extracting notes freely is not reliable: it kept progress
  and obsolete facts, and turned a one-off instruction into a rule.
- The `Requirements` and `Decisions` bullets of compaction summaries are good
  material and need no model: 7 summaries gave 56 distinct items.
- The local model compares two notes well: 12 of 12 pairs right, about 2
  seconds each. The pairs were hand-made and clear.

## What Changes

- **Capture, in code:** those bullets, the operator's corrections and `Key
  Learnings` sections, from every session of a roster agent.
- **Review, in the background:** each new note is compared with the similar
  ones already stored.
  - Same: one more session supports it.
  - Contradicts: the newer one wins and the older is archived, never deleted.
  - Different: it is a new candidate.
- **Confirmation:** a candidate becomes memory when a second session repeats
  it, or when the operator confirms it.
- **Recall:** confirmed notes of that agent, up to 4 KiB, at session start;
  everything else by search.
- **Past sessions** go through the same path once.
- **`learn`, `LEARNED.md` and its branches are removed** after a month in
  which this works. Rules and skills still change only by a reviewed edit.

## Capabilities

### New Capabilities
- `agent-memory`: capture, review, confirmation and recall.

### Modified Capabilities
- `retinue-learn`: removed.
- `doctor`: the learning check becomes a memory check.

## Impact

- A host timer that reads sessions, the plugin (session start), `learn.py`,
  the `learn` skill, the doctor.
- Sessions that never compact give only corrections and `Key Learnings`.

## Open question

the work org's sessions: whether this new store of company content needs the
CTO's approval. Until the operator says so, it covers only `agents` and
`jairoegc`.
