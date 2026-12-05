## ADDED Requirements

### Requirement: A question is split into disjoint angles before any scout runs
The planner SHALL turn a research question into a list of angles. Each angle SHALL carry a one-line brief and a list of the neighbouring angles it does not cover. The planner SHALL propose the scout count, within the operator's cap.

#### Scenario: Angles do not overlap
- **WHEN** the question is "find robot providers in Latin America"
- **THEN** the plan lists angles such as region by robot type by source type, and each names what the others cover

### Requirement: The operator approves the plan before scouts start
The engine SHALL store the plan as a draft and SHALL start no scout until the operator approves it. The operator MAY drop angles, add angles or change the count; the engine SHALL then show the changed plan again.

#### Scenario: Nothing runs unapproved
- **WHEN** a plan is stored and the operator has not approved it
- **THEN** no scout is started and no credit is spent

### Requirement: A run shows its cost and provider split before it starts
After the plan is approved, the engine SHALL show the scout count, how many scouts land on each provider and the estimated credits, and SHALL start the run only on the operator's confirmation. A run SHALL stop and report what it has when it reaches its scout, token or credit cap.

#### Scenario: Spill onto the subscription is visible
- **WHEN** the allowed providers cannot carry every scout
- **THEN** the preview names how many scouts would run on the Claude subscription

### Requirement: Each scout is routed to the first allowed provider
For each scout the engine SHALL walk the roster's provider order and use the first provider that is approved for the scout's data class and available, the Claude subscription last. Each provider SHALL have a concurrency cap, and a scout that does not fit SHALL go to the next provider.

#### Scenario: A small local model is not flooded
- **WHEN** 60 scouts are ready and the local model's cap is 2
- **THEN** at most 2 run on it at once and the rest run on the next allowed providers

### Requirement: A scout returns structured findings only
A scout SHALL return JSON findings with name, URL, claim, evidence URL and angle, and no prose. A scout that finds nothing SHALL say so, and that result SHALL be kept.

#### Scenario: Malformed output is not merged
- **WHEN** a scout returns text that is not valid findings
- **THEN** the run records the failure for that angle and merges nothing from it

### Requirement: Overlap is merged by code and counted as confidence
The engine SHALL dedupe findings by normalized domain and name in code, without a model. Each merged row SHALL record how many scouts found it.

#### Scenario: Two scouts find one company
- **WHEN** two scouts report the same domain
- **THEN** the table has one row for it, with a count of two

### Requirement: Rows are verified and never silently dropped
The verifier SHALL fetch the evidence of every row found once and of a random sample of the rest. A row whose evidence does not support its claim SHALL be marked `unverified` and kept.

#### Scenario: A hallucinated source
- **WHEN** a row's evidence URL does not mention the claim
- **THEN** the row stays in the table marked `unverified`

### Requirement: Scouts of a public question see nothing of the operator's orgs
For a question that names no org content, a scout's prompt SHALL hold only the question and its angle. For a question about an org's repo, the engine SHALL first reduce the repo to a neutral description, with no code, names or secrets, on a provider approved for that org's content, and scouts SHALL see only that description. Secret-class content SHALL never enter a scout's prompt.

#### Scenario: Repo question
- **WHEN** the operator asks for repos similar to a company repo
- **THEN** scouts receive a neutral description and never the repo's files or its name

### Requirement: Output is a table, and a PDF goes through the docs agent
The engine SHALL write the merged table as Markdown, CSV or a workbook. When a PDF is asked for, the engine SHALL hand the table and a short summary to the `docs` agent, which SHALL return a draft on the company template.

#### Scenario: A PDF is requested
- **WHEN** the operator asks for a PDF of a finished run
- **THEN** `docs` receives the table and summary and returns a draft; the scout agent writes no template
