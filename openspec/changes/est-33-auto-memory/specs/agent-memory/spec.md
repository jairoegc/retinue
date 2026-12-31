## ADDED Requirements

### Requirement: Memory stays inside its org and its agent
Each org SHALL have its own local store and each agent its own project in it.
A session SHALL reach only its own org's store. Cloud and synchronisation
SHALL be off.

#### Scenario: Another org's memory
- **WHEN** an Acme session searches for a Globex project
- **THEN** it finds nothing

### Requirement: Notes are captured without the agent and without plan tokens
After a session rests, code SHALL take the rules and decisions from its
compaction summaries, the operator's corrections and its key learnings, and
store them as candidates with agent, session and date. A subagent or
delegated session SHALL give only its key learnings: its rules and decisions
are its task's. No provider that spends
plan tokens SHALL be called. Text the secrets guard refuses SHALL NOT be
stored.

#### Scenario: The agent never saved anything
- **WHEN** a session compacts and ends without calling a memory tool
- **THEN** its decisions are stored as candidates at the next run

#### Scenario: Past sessions
- **WHEN** capture is turned on for an agent
- **THEN** its earlier sessions are processed once, oldest first

### Requirement: New notes are reviewed against the old ones
Each new note SHALL be compared with the similar notes of the same agent. A
note the model calls the same under both of its prompts SHALL add one
supporting session. No note SHALL be archived without the operator, and none
deleted. When the local model does not answer, the note SHALL wait as a
candidate.

#### Scenario: A decision changed
- **WHEN** a new note contradicts a confirmed one
- **THEN** both remain with their dates until the operator archives one

#### Scenario: Local model down
- **WHEN** the local model is not reachable
- **THEN** candidates are stored and compared at a later run

### Requirement: Only the operator confirms a note
A candidate SHALL become memory only when the operator confirms it. The
sessions that support it SHALL be counted, repeats inside one session once,
and the list SHALL show the most supported first.

#### Scenario: An old rule said again
- **WHEN** two sessions state the same note
- **THEN** it is still a candidate, with two supporting sessions

#### Scenario: Repeated in seven summaries of one session
- **WHEN** a bullet appears in every summary of one long session
- **THEN** it is still a candidate

### Requirement: Recall is bounded and dated
A session SHALL start with at most 4 KiB of its agent's confirmed notes, each
with its date. Candidates and archived notes SHALL appear only in a search and
SHALL say what they are. Memory SHALL NOT count as an approval or as a rule.

#### Scenario: New session
- **WHEN** a session starts for an agent with 200 confirmed notes
- **THEN** it receives at most 4 KiB, and the rest is found by searching
