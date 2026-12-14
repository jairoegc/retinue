# Probes 1.1 and 1.2 — what was run and what it showed

Both were run on 2026-12-09. No probe could make a throwaway server load the
plugins at all: with the real plugin list (gate, then retinue) and with a
marker plugin listed first, `setup` never ran, with no session, after a
session list, after a session create, after a move, or after a prompt. Those
probe servers shared the live XDG dirs of the session that started them, so
their sessions landed on the live server; the reference sessions were "probe"
and were removed afterwards.

What the probes did establish:

- On the live server, the mail delivery tick runs while a session's folder is
  loaded (the mailbox store's mtime advances every 15 s), and the plugin is
  set up per folder.
- `ensure`'s create-then-move does not set a folder up, so it never was what
  made delivery run.
- The front-end's thread list carries `projectId` and no folder;
  `t3 project list --json` does not exist. A hand-opened thread cannot be
  matched to a session. One thread exists and it is already recorded.

See design D4 and D6 for the decisions these led to.
