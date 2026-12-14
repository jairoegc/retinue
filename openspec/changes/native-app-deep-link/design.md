# Design

## Context

Links today are `<address>/<environment id>/<bare thread uuid>`
(front-end-delivery D5). ntfy opens a `Click` target with the phone's default
handler, so a native app opens only for a scheme or verified domain it has
registered. A tailnet address is neither.

## Goals / Non-Goals

**Goals:**
- One tap from the notification to the thread in the native app, when possible.
- The web link remains the default and the fallback.

**Non-Goals:**
- Reaching the app through T3 Connect or any third-party relay (policy: off).
- Changing what the notification says; it still carries pointers only.

## Decisions

### D1. Probe before building
Read T3 Code's own documentation and shipped app manifests for a URL scheme or
associated-domain declaration, and test one tap on the operator's phone. The
result (scheme, route shape, or "none") is recorded here. No code until then.

### D2. The scheme is operator configuration, not a constant
If a scheme exists, it goes in `notify.front_end` (`app_scheme`, optional),
so an app version change needs an edit, not a release. The link check allows
exactly that scheme and nothing else.

### D3. Web link is the fallback
No `app_scheme` set: today's behavior. An app link never replaces the web link
silently; the operator turns it on.

## Risks / Trade-offs

- The app may have no scheme at all; then the change ends as a recorded "no".
- Some phones show a prompt for custom schemes; acceptable.
- ntfy's `Click` takes one target; an `Actions` button could offer both web and
  app links if tapping the body proves unreliable.
