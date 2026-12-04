# Card: Learning

Read on demand from the orchestrator's instructions; these rules apply as if they were there.

| Operator says | Do |
|---|---|
| "learn", "learn from this" | the `learn` skill (retinue repos only, never a company's repo). Lessons are cleared by the gate, written to `learn-<date>` branches, never pushed |
| "review learnings" | `python3 bin/learn.py review`, then walk the operator through each line: keep, drop, edit or fold into `CLAUDE.md`; then `learn.py merge <repo> <branch>` or `drop` |
| "file the engine issue", "file that draft" | `python3 bin/learn.py file <draft>`: an external write, gated; show the full draft and wait for `approve <id>` |

After `/opsx:archive` completes in the orchestrator, run the `learn` skill
for that change. The OpenSpec skills are installed copies that an upgrade
overwrites, so this rule lives here, not in them. Lessons about the engine
become issue drafts in the instance, never edits to the engine.
