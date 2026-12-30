# Tasks

## 1. Settings and names (tests first)

- [x] 1.1 `bin/instance.py`: load and check `orgs.<org>.workflow`; `instance.example` shows one Jira and one Linear org
- [x] 1.2 `bin/workflow.py`: build and check the branch, change and commit names from key, slug and type (pure functions, tests in tests/test_workflow.py)
- [x] 1.3 `workflow.py start`: branch and change together, all or nothing; spikes without a change

## 2. Status

- [x] 2.1 Stage from git and OpenSpec, for one repo; tested on a scratch repo at each stage
- [x] 2.2 `workflow.py status [--item KEY --status NAME]`: one line per item, mismatches, "no item"
- [x] 2.3 `workflow.py ready`: yes or no for merging the pull request, with the reason
- [x] 2.4 Release facts: branches reached, final or candidate tag, artifact to confirm
- [x] 2.5 `workflow.py release <version>`: items since the last final tag, commits with no key, text for the PR, ready for production or not

## 3. Use

- [x] 3.1 `devtask.py start --item`; the key in the task record and in `list`
- [x] 3.2 Session rule block from the org's settings, at most 1 KiB
- [x] 3.3 Doctor: broken `workflow` settings, and open changes with no item, as a note

## 4. Rollout

- [ ] 4.1 Operator: Linear states and merge rules in EST and PRO, then CHI (EST and PRO done)
- [x] 4.2 Operator: `workflow` settings for `jairoegc`; run one real EST item through every stage, with one failed QA
      (EST-36, confirmed by the operator 2026-12-30)
- [ ] 4.3 Later, on the operator's word: PR to the work org's guide repo (QA in the PR to `dev`, archive inside it)
- [ ] 4.4 The other orgs; the work org after 4.3 and a check of its live Jira status names
      (the work org was turned on early, 2026-12-29, on the operator's word;
      4.3 and the status check are still open)
