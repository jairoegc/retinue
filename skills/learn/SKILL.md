---
name: learn
description: Turn a retinue session's lessons into reviewed edits in the repo that owns them. Use when the operator says "learn", "learn from this" or "/learn" in a retinue session, and after every /opsx:archive in the orchestrator. Retinue repos only: never in a company's repo.
---

# Learn

Run from a retinue repo: the instance, or a personal agent's repo (gate,
admin, docs, doctor, swarm). If your folder is a recruited developer's repo,
or no roster agent's home, stop and say so: that repo learns by its
company's own rules, not by this skill.

Helper: `python3 <engine>/bin/learn.py` (the engine path is in the
orchestrator's `CLAUDE.md`). Nothing here pushes, and nothing edits the
engine.

## 1. List the lessons

Review the session (or, after an archive, that change's work). Write each
lesson as **one line**: what to do or avoid, and why in a clause. Skip
anything already captured: a GOTCHA comment written today, a design note, an
existing `LEARNED.md` line. Say what you skipped and where it already lives.

## 2. Give each lesson one owner

| The lesson is about | Goes to |
|---|---|
| the instance, or how the operator runs the retinue | the instance's `LEARNED.md` |
| one agent's job | that agent's own `LEARNED.md` |
| the engine as a product (a bug, a missing feature) | an engine issue draft |
| the operator's preferences | nothing: auto-memory keeps those |
| a company's work, a client, a person | nothing: their own process keeps it |

## 3. Let the gate clear the lines

Send every line headed for a `LEARNED.md` or a draft in one call:

```
python3 <engine>/bin/learn.py classify "<line 1>" "<line 2>" ...
```

It prints `kept` and `dropped`. Write only `kept`. Tell the operator each
dropped line and its class. If the gate can't be reached, write nothing and
show the lessons to the operator instead.

## 4. Write

- **Your own repo** (the instance from the orchestrator, or your own repo in a
  standalone session): `learn.py commit <your repo> "<line>"...`.
- **Another agent's lesson:** hand it over with
  `delegate.py <agent> "<the cleared lines, and: append them with learn.py
  commit on your own repo>"`. Each agent writes only its own home.
- **An engine lesson:** `learn.py draft "<title>" "<problem, evidence,
  suggested fix>" <label>...` writes a draft in `engine-issues/`. No persona
  or company names. Filing is `learn.py file <draft>`, a gated external write:
  show the operator the full text, then wait for their `approve <id>`.

Commits land on `learn-<YYYYMMDD>` in a worktree beside the repo. They never
switch anyone's checkout.

## 5. Report

One short list: each lesson, its owner, and where it landed; what the gate
dropped and why; what you skipped as already captured. End with how to
review: "review learnings".

## Reviewing (`review learnings`)

`learn.py review` lists every open learn branch with its lines and age. Walk
the operator through them line by line: **keep**, **drop**, **edit**, or
**fold** into the repo's `CLAUDE.md` rules (and out of `LEARNED.md`). Edit
the lines in the worktree, commit, then `learn.py merge <repo> <branch>`
(the repo's checkout must be on `dev`; it is never switched for you) or
`learn.py drop <repo> <branch>`.
