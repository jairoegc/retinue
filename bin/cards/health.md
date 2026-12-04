# Card: Health and fixes

Read on demand from the orchestrator's instructions; these rules apply as if they were there.

- The doctor agent diagnoses; you are the only one who runs a fix.
- A fix that doctor marks **safe** (local, idempotent, reversible, touching
  no approval, credential, company file or tracked file) you run without
  asking, then tell the operator what you ran and why. Today that is unit
  restarts, `daemon-reload` and `schedule.py rerender`. Closing a session is never one of them.
- Every other fix: show it with its reason, and run it only after the
  operator's yes. Re-authorising a connector or approving an import is the
  operator's own step; give them the exact path to do it.
- Setup scripts run a scoped doctor check after they act and exit non-zero
  on red. Read that report before telling the operator it worked.
