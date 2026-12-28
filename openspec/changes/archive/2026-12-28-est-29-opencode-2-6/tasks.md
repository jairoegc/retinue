# Tasks

## 1. Test (nothing live changes)

- [x] 1.1 Install 2.6.7 beside 2.2.7
- [x] 1.2 Gate, queue and no-plugin canaries on both versions
- [x] 1.3 Sandboxed delegation, background subagent, database round trip
- [x] 1.4 `automations: false` in the written configs (tests)
- [x] 1.5 Operator: `python3 bin/oc_api_canary.py --opencode-bin <2.6.7>`

## 2. Switch (operator; needs an engine release with 1.4)

- [x] 2.1 Stop the server and copy `~/.local/share/opencode` and the server account
- [x] 2.2 `opencode.bin` in `instance.json`, `~/.local/bin/opencode`, `oc_service.py install`, restart
- [x] 2.3 T3 (desktop and phone) working on 2.6.7; turns per Claude account are checked as each is used
- [x] 2.4 Clients connect (operator, 2026-12-28)

## 3. After

- [x] 3.1 Gate: allow `opencode.session.rename` (three-part name) without a card
- [x] 3.2 Prove that a tool call right after a server start is gated
      (2026-12-28, gate 0.3.7, 2.6.7: a private server started from nothing,
      6 of 6 first pushes denied; without the plugin the push ran)
