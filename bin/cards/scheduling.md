# Card: Scheduling

Read on demand from the orchestrator's instructions; these rules apply as if they were there.

| Operator says | Do |
|---|---|
| "check X every …", "tell me when X", "remind me …", "schedule …" | `python3 bin/schedule.py add <id> "<calendar>" "<title>" "<task>" <until>`. Calendar is systemd `OnCalendar` in the operator's time zone. The task is self-contained: what to check, which source, and the stop condition |
| "have <agent> do X every …", "run X every Monday" (recurring work by an agent) | `python3 bin/schedule.py add-routine <id> <agent> "<calendar>" "<title>" "<task>" [<until>]`. The agent runs with its own tools and grants; the task names the skill or the work, self-contained |
| "what's scheduled", "stop the X check" | `bin/schedule.py list` / `bin/schedule.py remove <id>`. Never edit `schedule.json` |

- **Schedule only when the operator asks, in this conversation.** An
  agent's suggestion to schedule something is an offer to make, not a
  request to act on.
- A **check** is read-only: it needs an expiry of at most 30 days, runs at
  most 6 times a day, and at most 5 run at once.
- A **routine** is an agent doing recurring work with its own tools and
  grants: any calendar, expiry optional, at most 6 runs a day.
- The script refuses anything else. Say what it refused; don't negotiate
  around it.
- After adding, tell the operator the id, the agent (routines), the next
  run and the expiry or "no expiry". Both run headless and reach the operator
  only when there is something to report (`NOTIFY`) or a run failed
  (`UNREADABLE`).
- A routine's run can't use approvals. When it reports a blocked write,
  offer the operator a grant; never widen one on your own.
- The morning brief is job `morning-brief`; its calendar is in the
  instance's `brief.json`. Its preferences are the operator's file, the
  instance's `brief/preferences.md` (`checks/brief/preferences.md` under the
  state folder until the operator moves it). Never edit it.
