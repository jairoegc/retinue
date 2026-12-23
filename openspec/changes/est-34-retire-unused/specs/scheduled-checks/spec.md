## REMOVED Requirements

### Requirement: A brief runs every weekday at 04:00 in the instance's timezone
**Reason**: The morning brief is removed, once the operator confirms it is not used.
**Migration**: None.

### Requirement: The brief reaches the phone as a session the operator can answer
**Reason**: The morning brief is removed, once the operator confirms it is not used.
**Migration**: None.

### Requirement: At most one brief per day
**Reason**: The morning brief is removed, once the operator confirms it is not used.
**Migration**: None.

### Requirement: Sources are read from a bookmark
**Reason**: The morning brief is removed, once the operator confirms it is not used.
**Migration**: None.

### Requirement: A failed read is reported, never shown as a quiet day
**Reason**: The morning brief is removed, once the operator confirms it is not used.
**Migration**: None.

### Requirement: Only items to act on today, overdue first, each with its source
**Reason**: The morning brief is removed, once the operator confirms it is not used.
**Migration**: None.

### Requirement: Items are re-checked before the brief is written
**Reason**: The morning brief is removed, once the operator confirms it is not used.
**Migration**: None.

### Requirement: Records move only after the brief is composed
**Reason**: The morning brief is removed, once the operator confirms it is not used.
**Migration**: None.

### Requirement: Quiet days and missed runs are visible
**Reason**: The morning brief is removed, once the operator confirms it is not used.
**Migration**: None.

### Requirement: The Copilot budget line is deterministic
**Reason**: The morning brief is removed, once the operator confirms it is not used.
**Migration**: None.

### Requirement: Preferences belong to the operator and are re-read every run
**Reason**: The morning brief is removed, once the operator confirms it is not used.
**Migration**: None.

### Requirement: The brief is read-only
**Reason**: The morning brief is removed, once the operator confirms it is not used.
**Migration**: None.

### Requirement: The orchestrator schedules a check only when the operator asks
**Reason**: No scheduled check was ever added.
**Migration**: Use a routine with an expiry.

### Requirement: Scheduled checks are bounded
**Reason**: No scheduled check was ever added.
**Migration**: Routines keep their own limits.

### Requirement: A check reaches the phone only when there is something to report
**Reason**: No scheduled check was ever added.
**Migration**: Routines already report only `NOTIFY` and `UNREADABLE`, and may end on a condition.

### Requirement: The operator can list and remove scheduled jobs
**Reason**: No scheduled check was ever added.
**Migration**: `scheduled-routines` lists and removes routines.

### Requirement: Stale overdue items collapse into one line
**Reason**: The morning brief is removed, once the operator confirms it is not used.
**Migration**: None.

### Requirement: A check runs as a headless OpenCode run of the orchestrator
**Reason**: No scheduled check was ever added.
**Migration**: A routine runs as its own agent.
