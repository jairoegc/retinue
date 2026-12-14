# Tasks

## 1. Probe

- [ ] 1.1 Search T3 Code's documentation and the shipped iOS/Android app for a custom URL scheme or associated domains; record the answer and a thread's app address in design D1
- [ ] 1.2 Send one test push whose `Click` is that app address and tap it on the phone; record what opens
- [ ] 1.3 If no scheme exists, record it in design D1, archive the change and stop

## 2. Link

- [ ] 2.1 Add optional `notify.front_end.app_scheme`, validated like `address`; tests cover set, unset and malformed
- [ ] 2.2 Build the app link from the thread in `front_end_link`; tests cover a known thread, an unknown one and the fallback
- [ ] 2.3 Let `link_ok` allow exactly the configured scheme; a test shows any other scheme is still dropped

## 3. Finish

- [ ] 3.1 With the operator's setting on, an approval notification opens the thread in the app
- [ ] 3.2 Full suite and `openspec validate native-app-deep-link --strict` pass
