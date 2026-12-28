# scout-research Specification

## Purpose
Scout research: parallel fetch-only scouts return cited rows that a verifier checks against the pages they cite, under a preview of cost and provider split before the run starts.

## Requirements

### Requirement: A question is split into disjoint angles before any scout runs
The planner SHALL turn a research question into a list of angles. Each angle SHALL carry a one-line brief and a list of the neighbouring angles it does not cover. The planner SHALL propose the scout count, within the operator's cap.

#### Scenario: Angles do not overlap
- **WHEN** the question is "find robot providers in Latin America"
- **THEN** the plan lists angles such as region by robot type by source type, and each names what the others cover

### Requirement: The operator approves the plan before scouts start
The engine SHALL store the plan as a draft and SHALL start no scout until the operator approves it. The operator MAY drop angles, add angles, edit an existing angle's brief or change the count; the engine SHALL then show the changed plan again.

#### Scenario: Nothing runs unapproved
- **WHEN** a plan is stored and the operator has not approved it
- **THEN** no scout is started and no credit is spent

### Requirement: A run shows its cost and provider split before it starts
After the plan is approved, the engine SHALL show the scout count, how many scouts land on each provider and the estimated credits, and SHALL start the run only on the operator's confirmation. A run SHALL stop and report what it has when it reaches its scout or credit cap.

#### Scenario: Spill onto the subscription is visible
- **WHEN** the allowed providers cannot carry every scout
- **THEN** the preview names how many scouts would run on the Claude subscription

### Requirement: Scout caps and costs come from the roster
The caps, the providers scouts may use, each provider's concurrency cap, model and credits per scout, and the default scout count SHALL come from an optional `scout` block in the roster (`providers.<name>.{cap,model,credits}`, `max_scouts`, `max_credits`, `default_count`). The preview SHALL warn when a credit-billed provider (Copilot) carries scouts but has no `credits` value, because the estimate leaves it out.

#### Scenario: Credits are not recorded for a provider
- **WHEN** Copilot carries scouts and the roster scout block has no `providers.copilot.credits`
- **THEN** the preview carries a warning that the estimate omits it

### Requirement: Each scout is routed to the first allowed provider
For each scout the engine SHALL walk the roster's provider order and use the first provider that is approved for the scout's data class and available, the Claude subscription last. Each provider SHALL have a concurrency cap, and a scout that does not fit SHALL go to the next provider.

#### Scenario: A small local model is not flooded
- **WHEN** 60 scouts are ready and the local model's cap is 2
- **THEN** at most 2 run on it at once and the rest run on the next allowed providers

### Requirement: A scout returns structured findings only
A scout SHALL return JSON findings with name, URL, claim, evidence URL and angle, and no prose. A scout has web fetch only (no search tool): it searches by fetching a search page and reads results with fetch. A scout that finds nothing SHALL say so, and that result SHALL be kept.

#### Scenario: Malformed output is not merged
- **WHEN** a scout returns text that is not valid findings
- **THEN** the run records the failure for that angle, merges nothing from it and keeps the raw answer in the run folder

#### Scenario: The planner returns no plan
- **WHEN** the planner's answer is not a valid plan
- **THEN** the raw answer is kept in the run folder and its path is reported

### Requirement: Overlap is merged by code and counted as confidence
The engine SHALL dedupe findings by normalized domain and name in code, without a model. Each merged row SHALL record how many scouts found it.

#### Scenario: Two scouts find one company
- **WHEN** two scouts report the same domain
- **THEN** the table has one row for it, with a count of two

### Requirement: Rows are verified and never silently dropped
The verifier SHALL fetch the evidence of every row found once and of a random sample of the rest, and SHALL keep every row. A row whose evidence loaded and names the entity with some of its claim SHALL be `verified`. A row whose evidence pages loaded but do not back it SHALL be `unsupported`.

#### Scenario: A hallucinated source
- **WHEN** a row's evidence page loads and does not mention the entity
- **THEN** the row stays in the table marked `unsupported`

#### Scenario: A page that cannot be fetched
- **WHEN** every evidence URL of a row fails to fetch
- **THEN** the row stays in the table marked `unreachable`, apart from `unsupported`

#### Scenario: Evidence that could not be fetched at all
- **WHEN** a row's evidence could not be fetched at all
- **THEN** the row SHALL be `unreachable`, which is not evidence against it (a blocked site, or a page that renders with JavaScript)

#### Scenario: A row not looked at
- **WHEN** a row was not looked at
- **THEN** it SHALL stay `unchecked`

#### Scenario: Status counts
- **WHEN** the rows have been verified
- **THEN** the engine SHALL print how many rows hold each status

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
