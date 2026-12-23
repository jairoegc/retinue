# Tasks

## 1. Spike

- [ ] 1.1 Find the listing command for the pinned OpenCode version that works in an account's XDG environment
- [ ] 1.2 Find why `github-copilot/auto` is listed on the server and not offered to a delegation account (the catalogue cache, the plugin's filtering, or server-only); record the answer in the design

## 2. Listing and cache

- [ ] 2.1 `bin/provider_models.py`: list per account with a time limit, write `state/provider-models.json` with a timestamp; parser tests
- [ ] 2.2 Refresh after `oc_auth.py` logs in, and in the deep check

## 3. Doctor

- [ ] 3.1 Passive check: tier and pin ids against the cache; red, amber, server-only, stale cache
- [ ] 3.2 Replacement suggestion (same family, highest version); tests

## 4. Error text

- [ ] 4.1 `login_hint` only on auth errors; "Model unavailable" names the account and the model (issue #2)
- [ ] 4.2 Tests for both messages; close issue #2 from the commit (operator approves the push)

## 5. Proof

- [ ] 5.1 Run the doctor against today's roster: the stale Copilot ids show red with suggestions
- [ ] 5.2 Specs, strict validation
