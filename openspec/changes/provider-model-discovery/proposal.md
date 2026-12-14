# Proposal

Status: proposed for the future, not scheduled (operator, 2026-12-14).
Fixes engine issue #2.

## Why

On 2026-12-14 a delegation to `github-copilot/auto` failed with "Model
unavailable", even though the server's model list includes `auto`, and the
engine wrongly blamed the login (issue #2). Several roster tier ids for
Copilot (`gpt-6.1-sol`, `gemini-4-carbon`, `gemini-4-hydrogen`,
`claude-haiku-4.5`) are no longer in the server's list either. Nothing
notices: a stale id only surfaces when a delegation fails on it and falls
over. Each delegation account has its own model list, which can differ from
the server's, and no tool shows it.

## What Changes

- A model listing per delegation account: the model ids OpenCode offers in
  that account's environment, read the same way a run would see them, with
  no secret leaving the account.
- A doctor check, passive and cached, for each roster provider tier and
  each model an agent pins. It reports:
  - **red**: no account of that provider offers the id;
  - **amber**: some org accounts offer it and others don't;
  - green otherwise.

  It names a close replacement from the list where one exists. It never
  edits the roster: that's the operator's file.
- The login hint (`delegate.py`) fires only on an auth error. For "Model
  unavailable" it says which account doesn't offer the model, and the run
  falls over as it does today.
- A spike that finds why `auto` is listed on the server but not offered to
  delegation accounts, with one of two outcomes:
  - the account's model catalogue needs a refresh step, which the engine
    then does at login and on a schedule; or
  - `auto` is server-only, and the doctor explains that instead of
    calling it stale.

## Capabilities

### New Capabilities

### Modified Capabilities
- `doctor`: the passive check covers the roster's model ids against each
  account's model list.
- `provider-routing`: a "Model unavailable" failure is reported as an
  unoffered model, not a login problem.

## Impact

- New `bin/provider_models.py`: list models per account (OpenCode CLI in
  the account's XDG environment, standalone, with a time limit), cached in
  the state folder with a date.
- `bin/doctor.py`: the new check under the providers area.
- `bin/delegate.py`: `login_hint` and the failure text.
- `bin/oc_auth.py`: refresh the model list after a login, if the spike
  shows that's needed.
