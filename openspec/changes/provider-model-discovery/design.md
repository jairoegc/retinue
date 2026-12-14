# Design

## Context

Delegation accounts are per provider and org (`copilot-nidatech`, ...),
each with its own login store and cache. The server account is separate.
On 2026-12-14, after a fresh Copilot login, `gpt-6.1-terra` reached GitHub
from a delegation account (quota error), while `auto` failed locally with
"Model unavailable". `opencode_providers.provider_blocks` adds no model
whitelist, so the restriction isn't the engine's config. It's the account's
catalogue or the provider plugin's model filtering.

## Goals / Non-Goals

**Goals:**
- Stale or unoffered model ids are visible before a delegation fails on
  them.
- An error message that points at the real cause.

**Non-Goals:**
- Editing the roster automatically.
- Choosing models by price or quality (the effort-routing spec owns
  that).

## Decisions

### D1. List models in the account's own environment
Run the OpenCode model listing with the account's XDG folders and a time
limit, outside any session, the same way `oc_auth.py` builds the
environment. That's the only list that matches what a delegation sees. The
server's list is shown next to it, for contrast.

### D2. Cache, don't call on every doctor run
The listing goes to `state/provider-models.json` with a timestamp. The
passive doctor reads the cache and marks it stale after 7 days; the deep
check and `oc_auth.py` refresh it. The passive check stays free and
offline.

### D3. Hint by error class
`login_hint` fires on 401 and 403 or an auth-worded error only. "Model
unavailable" maps to: "the `<provider>-<org>` account does not offer
`<model>`", plus "(the server does)" when the server's list has it.

### D4. Replacement suggestion
The nearest id in the same family (same prefix, then the highest version)
is offered as text, for the operator to copy into the roster.

## Risks / Trade-offs

- [The listing CLI changes between OpenCode versions] → the parser is
  tested against the pinned version, and the doctor shows "listing
  unreadable" instead of red.
- [Listing may itself hit the provider] → it runs only in the deep check or
  after a login, never in the passive one.
