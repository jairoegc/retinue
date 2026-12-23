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
sessions that support it, and a second id confirms it.

### D4. The model answers one question
For each new note, Engram's text search returns the closest few. The local
model gets one pair and answers `same`, `contradicts` or `different`. Any other
answer, or no model, leaves the note as a candidate for the next run.

### D5. Corrections are kept as the operator wrote them
A correction is an operator line that code matches by pattern, stored
literally with the sentence it answers. It is still a candidate: the T1
memory spike turned "do 1" into a standing preference.

### D6. Secrets and origin
Every note passes the secrets guard before it is stored, and keeps its agent,
session and date. A note is never an approval or a rule.

## Rejected

- Free extraction by the local model: see the spikes in the proposal.
- Hermes' background review: it uses the main model, so it spends plan tokens.
- A separate index of whole sessions: compaction summaries stored in Engram
  are searchable already. To be added only if that proves too thin.
