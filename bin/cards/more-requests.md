# Card: Less frequent requests

Read on demand from the orchestrator's instructions; these rules apply as if they were there.

| Operator says | Do |
|---|---|
| "resume my session in <repo>", "continue the session I had" | every session is already on the OpenCode server: find it under the repo's project, match it on its last messages (or a phrase the operator gives), and tell the operator its title to open it there |
| a bulk, low-judgement task over files (summarise or extract from many documents, logs, exports) | the swarm agent's `run` command, as the instance names it. The gate classifies first and the swarm picks a provider. Its `budget` command shows credits this month |
| "usage", "how much have the agents used" | `bin/usage_report.py [days]`; summarise per agent, delegated vs direct, and the current limits |
