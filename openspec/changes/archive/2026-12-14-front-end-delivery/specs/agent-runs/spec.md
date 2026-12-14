## REMOVED Requirements

### Requirement: The orchestrator session exists after a restart
**Reason**: The operator opens one thread per topic. The guaranteed session is
never used, does not show in the front-end, and comes back each time it is
closed.
**Migration**: Reinstall the server unit and close the leftover session once.
Mail, briefs and reports open their own sessions.
