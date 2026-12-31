# Design

A first version, to be checked when step 6 starts.

## Decisions

### D1. One store per org, one project per agent
The store per org already exists and keeps orgs apart by folder. Inside it,
each repo or agent is one Engram project. A session reads only its own.

### D2. The host reads sessions, not the agent
A user timer reads new sessions since its last bookmark, outside any box, so
no agent needs access to another session. It runs when the machine is idle.

### D3. Count sessions, not summaries
Repeats inside one session are carried-over text. A note keeps the ids of the
sessions that support it, to order the operator's list. Nothing confirms by
repetition: a rule no longer true was confirmed that way on the first real run
(operator, 2026-12-31).

### D4. The model only joins repeats
For each new note, Engram's text search returns the closest few. The local
model gets each pair with two prompts (the spike's and the strict one in
task 1's results). Only when both answer `same` is the pair joined. Nothing is
archived on the model's word: recall shows each note's date and the operator
archives. With no model the note waits as a candidate. (Operator, 2026-12-31,
after task 1.)

### D5. Corrections are kept as the operator wrote them
A correction is an operator line that code matches by pattern, stored
literally with the sentence it answers. It is still a candidate: the T1
memory spike turned "do 1" into a standing preference. The pattern is wide
(a change said mid-line counts): on real sessions, matching only how a line
opens found nothing in 442 replies, and a wrong match is never confirmed by
itself.

### D6. Secrets and origin
Every note passes the secrets guard before it is stored, and keeps its agent,
session and date. A note is never an approval or a rule.

### D7. State lives beside the store
Engram's CLI has no candidate, confirmed or archived state and no supporting
sessions, so they are in `notes.db` in the org's store folder. Each note is
mirrored into Engram, labelled with its status, for search. A joined note
stays in `notes.db` and leaves Engram. A subagent or fork counts as its
source session. Implicit (unrecruited) agents are not captured.

## Task 1 results (2026-12-31): the comparison is not good enough as designed

50 real pairs labelled by the operator: 43 different, 6 same, 1 contradiction.

| Prompt | Agreement | `same` right / said | `contradicts` right / said |
|---|---|---|---|
| as in the spike | 41/50 | 4/8 | 1/6 |
| strict | 40/50 | 2/2 | 1/8 |
| strict, both orders agree | 41/50 | 1/1 | 0/4 |
| both prompts agree | 44/50 | 2/2 | 1/4 |

Always answering `different` would score 43/50. D4 cannot archive on the
model's word. The last row was found on the same pairs it is scored on.

## Rejected

- Free extraction by the local model: see the spikes in the proposal.
- Hermes' background review: it uses the main model, so it spends plan tokens.
- A separate index of whole sessions: compaction summaries stored in Engram
  are searchable already. To be added only if that proves too thin.
