# Proposal

## Why

A notification's link opens the front-end's web page in the phone's browser,
never the native iOS/Android app (front-end-delivery D5, checked 2026-12-14).
The operator answers approvals and mail from the phone, so one tap should land
in the app, on the thread.

## What Changes

- Find out, first, whether the T3 Code app registers a custom URL scheme or
  verified links, and what a thread's address looks like in it. Nothing else
  is built until that is known.
- If it does: the notifier can build an app link for a known thread, and the
  ntfy `Click` header carries it.
- If it does not: record that, keep the web link (installed as a home-screen
  app), and close the change with no code.
- A setting in `notify.front_end` chooses the link kind per operator; the web
  link stays the default and the fallback.

## Capabilities

### New Capabilities

### Modified Capabilities
- `front-end`: notification links may be app links, chosen by the operator,
  with the web link as the fallback

## Impact

- `bin/notify.py` (`front_end_link`, `link_ok`) and the ntfy channel's `Click`
  header. A custom scheme is not `http(s)`, so the link check (it drops any
  link off the front-end's or server's address) needs a deliberate exception.
- `instance.json` `notify.front_end` gains an optional key (operator-owned).
- No gate, mailbox or plugin change.
