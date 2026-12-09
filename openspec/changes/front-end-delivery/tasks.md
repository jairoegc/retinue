# Tasks

## 1. Probes

- [ ] 1.1 Restart a throwaway server with no sessions and check that the mail delivery tick runs; record the result in design D4
- [ ] 1.2 From a script the operator runs, list the front-end's threads and match them to server sessions by folder, model and creation time; record how many match exactly once in design D6, and drop group 4 if the match is unreliable
- [ ] 1.3 Open `<address>/<environment id>/<thread id>` on the desktop and the phone; record what each opens in design D5

## 2. Mail goes to the right session

- [x] 2.1 Choose the wake target by thread, then the mail session, then a new one (D1); tests cover each step, `hold`, `refuse` and a burst of five threads
- [x] 2.2 Post one escalation and one notification per tick for threads that close together (D3); a test closes 16 threads and finds one of each

## 3. Remove the guaranteed orchestrator session

- [ ] 3.1 Remove `ensure`, its `ExecStartPost` line and the creation in `health`; tests show a health tick with no sessions creates none
- [ ] 3.2 Update the doctor's `opencode` area; tests show it green with no orchestrator session and amber after a failed health record
- [ ] 3.3 Remove `ensure` from the engine docs; `grep -rn "oc_service.py ensure" bin docs` finds nothing

## 4. Threads opened by hand

- [ ] 4.1 Match a session to its thread and send mail turns through it (D6); tests cover one match, none and several
- [ ] 4.2 Count direct mail turns in the doctor's `front-end` area; a test shows the count

## 5. Notifications

- [x] 5.1 Read `notify.front_end` and build thread links (D5); tests cover a known thread, an unknown one, an encoded id and a link to another host
- [x] 5.2 Find a dev task's session by its task id; a test shows its closing notification links to its thread
- [x] 5.3 Notify once for an approval waiting over two minutes (D7); tests cover granted, declined, waiting and already notified

## 6. Verify

- [ ] 6.1 The full engine test suite and `openspec validate front-end-delivery --strict` pass
- [ ] 6.2 Reinstall the server unit and, on the operator's word, close the leftover orchestrator session; none exists after two health ticks
- [ ] 6.3 With a notification channel on, leave a harmless approval waiting; the phone gets one notification, and its link opens the front-end

## Workflow follow-up

- Archive this change without applying `self-notify`'s `agent-messaging` delta afterwards; it is already included here.
- Update the instance's `remote-session-access` spec, which still expects the orchestrator session after a restart.
