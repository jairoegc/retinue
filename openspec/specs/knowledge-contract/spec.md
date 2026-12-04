# knowledge-contract Specification

## Purpose
The knowledge contract: Git Markdown in the instance's knowledge roots is the
wiki the agents search and read. Each read returns a revision, agents can only
propose drafts (never edit), and access follows the roster and the doctor
reports broken roots.

## Requirements

### Requirement: An org's knowledge roots come from the instance
The contract SHALL take each project's Markdown roots from
`orgs.<org>.knowledge` in `instance.json`. An org that declares a lifecycle
and no `knowledge` list SHALL fall back to
`repo_root/<org>/<context_repo>`. An org that declares neither SHALL have no
knowledge, and a request naming it SHALL be refused with the projects that
exist. The engine SHALL name no org, repository or company in its code.

#### Scenario: An org with a context repo but no explicit list
- **WHEN** an org declares `lifecycle.context_repo` and no `knowledge`
- **THEN** its roots are that context repo under the repo root

#### Scenario: An unknown project
- **WHEN** a request names an org with no roots
- **THEN** it is refused and the refusal lists the projects that have roots

### Requirement: A document is addressed inside a root
A document id SHALL be the path under the repo root, and resolution SHALL
require the file to sit inside one of the project's roots. A path that
escapes the roots, or a file that is not Markdown, SHALL be refused.

#### Scenario: A path that climbs out
- **WHEN** a request names `<root>/../../etc/passwd`
- **THEN** it is refused as outside the project's roots

#### Scenario: Two roots with the same file name
- **WHEN** two of an org's roots each hold a `CLAUDE.md`
- **THEN** each is a distinct document id and each reads on its own

### Requirement: Reading returns the text and a revision
A read SHALL return the document's text, its title, and a revision derived
from the bytes read. The same bytes SHALL always give the same revision, and
any change to the bytes SHALL give a different one.

#### Scenario: The file changes under a reader
- **WHEN** a document is read, edited, and read again
- **THEN** the second read returns a different revision

### Requirement: A section is one heading with its subsections
A read naming a heading SHALL return that heading's text through its
subsections, stopping before the next heading of the same or a higher level.
Headings inside a code fence SHALL NOT be sections. An exact heading SHALL
win over a partial match, and a partial match on more than one heading SHALL
be refused with the candidates named.

#### Scenario: A parent heading
- **WHEN** an agent reads `## Conventions` and it has `### Style` under it
- **THEN** the returned text contains both, and stops at the next `##`

#### Scenario: An ambiguous partial heading
- **WHEN** `set` matches both `Setup` and `Setup again`
- **THEN** the read is refused and both headings are named

### Requirement: Search ranks the project's Markdown without an index
Search SHALL walk the project's roots on every request, skip version-control,
dependency and hidden folders, fold accents and case, and rank documents by
query terms, weighting a title or file-name hit above a body hit. It SHALL
report, per hit, the document id, its title, its revision, its score and the
matching line. It SHALL skip files it cannot read as text rather than fail.
It SHALL return at most 50 hits.

#### Scenario: An accented query
- **WHEN** a document says `diseño` and the query says `diseno`
- **THEN** the document is found

#### Scenario: An unreadable file in a root
- **WHEN** a root holds a Markdown file that is not UTF-8
- **THEN** the search skips it and still answers with the other documents

### Requirement: A proposal is a draft, never an edit
A proposal SHALL re-read the document, compare the caller's revision with the
live one, and refuse a mismatch with the live revision in the refusal. It
SHALL refuse an empty change and a change identical to the document. It SHALL
write one file under the instance's proposal folder holding the document id,
the project, the author, the revision, a unified diff and the proposed
content, and SHALL NOT modify the document. A proposal folder inside a
knowledge root SHALL be refused.

#### Scenario: A stale proposal
- **WHEN** an agent proposes against a revision older than the document's
- **THEN** the proposal is refused, the live revision is named, and no file
  is written

#### Scenario: A valid proposal
- **WHEN** an agent proposes against the live revision
- **THEN** a proposal file appears in the proposal folder and the document
  is byte-for-byte unchanged

### Requirement: Access follows the roster
The contract SHALL decide who may read a project from the caller's identity:
an agent in the roster may read every project whose roots sit inside one of
its `reads` paths, plus its own org; an id the roster does not know may read
its own org only; no identity SHALL mean the operator, who reads every
project. A request for a project the caller may not read SHALL be refused
with what it may read.

#### Scenario: A developer agent and its company context
- **WHEN** a developer agent of an org searches that org's context repo
- **THEN** it is answered without any extra grant

#### Scenario: A foreign org
- **WHEN** an agent whose reads hold no path under another org names that org
- **THEN** the request is refused

### Requirement: The server tool takes the caller from the session
The OpenCode tool SHALL send the calling session's folder, and the contract
SHALL derive the agent from it. An agent id supplied in the tool's input
SHALL be ignored. A session whose folder cannot be read SHALL be refused
before any request.

#### Scenario: A forged identity in the tool input
- **WHEN** a tool call carries another agent's id or another folder
- **THEN** the request is answered as the calling session's own agent

### Requirement: The doctor reports broken knowledge
The doctor SHALL report, in a `knowledge` area, a project root that is
missing or unreadable and a proposal folder that cannot be written, each with
its fix.

#### Scenario: A root that moved
- **WHEN** an org's root no longer exists
- **THEN** the doctor reports it for that org with the fix naming
  `orgs.<org>.knowledge`

### Requirement: A document id names its project
A read or proposal without a project SHALL take the project whose
knowledge roots hold the document. When no root or more than one holds
it, or a search names no project, the request SHALL be refused with the
list of projects. The roster's access check SHALL apply to the inferred
project as to a named one.

#### Scenario: Reading a search hit
- **WHEN** a session reads a document id returned by search, naming no
  project
- **THEN** the document is read from the project that holds it

#### Scenario: Searching with no project
- **WHEN** a search names no project
- **THEN** it is refused, naming the projects
