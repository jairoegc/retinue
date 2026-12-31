## REMOVED Requirements

### Requirement: The learn skill runs only in retinue repos
**Reason**: Automatic memory replaces the skill.
**Migration**: None; memory covers each roster agent.

### Requirement: Learn runs on demand and after every archive
**Reason**: Capture runs by itself after each session.
**Migration**: None.

### Requirement: Each lesson goes to the repo that owns it
**Reason**: Each agent has its own memory project.
**Migration**: An engine defect is filed as an issue in the tracker.

### Requirement: The gate clears every learned line
**Reason**: Notes stay in the local store of their own org.
**Migration**: The secrets guard still reads every note.

### Requirement: Each agent writes only its own repo
**Reason**: No agent writes lessons to a repo.
**Migration**: None.

### Requirement: Learned lines are committed to learn branches and reviewed in batches
**Reason**: Review is automatic and creates no branches.
**Migration**: Existing learn branches are kept. They are reviewed and merged with plain git, at the latest when their org's memory is turned on.

### Requirement: Learned lines are loaded by every session
**Reason**: Confirmed notes are given at session start.
**Migration**: Each `LEARNED.md` and its import line stay, and keep loading through the repo's `CLAUDE.md`, which needs none of the removed code. When the org's memory is turned on, the lines are imported as confirmed notes and the import line is removed.

### Requirement: Engine issues are filed only with approval
**Reason**: Engine defects live in the tracker, not in instance files.
**Migration**: A draft still in an instance becomes a tracker issue; creating one is still an external write.
