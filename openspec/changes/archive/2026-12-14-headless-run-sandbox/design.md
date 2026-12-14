# Design

## D1. bubblewrap, not a container or a new tool

bwrap 0.6.1 is on the host, needs no daemon, starts in milliseconds and was
proven with OpenCode 2.2.7 in the spike. openmoat cannot wrap OpenCode (its
Bun single-file build stops under `openmoat run`, their ADR-147). Strands
`box` does not list OpenCode and is in preview. A container adds an image to
maintain and a second copy of the toolchain.

## D2. Mount plan

Built by a pure function from the run spec, so it is unit-testable:

```
--ro-bind / /                      everything readable, nothing writable
--dev /dev --proc /proc
--tmpfs /tmp                       private temp
--bind <cwd> <cwd>                 the run's folder
--bind <add_dir> <add_dir>         each granted folder
--ro-bind <read_dir> <read_dir>    explicit (already readable; documents intent)
--bind <account> <account>         XDG dirs of the run's provider/org account
--bind <state> <state>             engine state: gate drafts, mailbox, logs
--bind <claude login> <same>       only for claude-agent runs: the org's
                                   CLAUDE_CONFIG_DIR (claude_login.py), which
                                   claude writes transcripts and token
                                   refreshes to
--tmpfs <hidden dir>               secrets store, ~/.ssh, ~/.config/gh,
                                   front-end stores, other accounts
--ro-bind /dev/null <hidden file>  ~/.git-credentials and similar files
--unshare-pid --die-with-parent --new-session
```

Order matters: bwrap applies mounts in argv order. Hides come first, then
the writable binds, so the run's own account reappears inside the hidden
accounts root (the one folder listed as reopenable). Any other writable
folder that contains or lies inside a hidden path is refused with an error,
never bound. A hidden path that does not exist is skipped (bwrap fails on a
missing mount source); a missing writable folder is an error. The hidden list comes from one
place: the gate policy's front-end stores plus a fixed engine list, so the
gate and the sandbox never disagree.

The state folder bind is wide (it holds the approvals folder). That is
acceptable because the gate refuses shell writes there and a delegated run
cannot record approvals; narrowing it to the subfolders a run writes is a
follow-up once we list them.

## D3. Credentials, not network

The run must reach its provider, so the network namespace is shared. Git
over HTTPS uses `credential.helper store` (`~/.git-credentials`), git over
SSH uses `~/.ssh`; both are hidden, so a push has nothing to authenticate
with. `GIT_TERMINAL_PROMPT=0` and `GIT_ASKPASS=/bin/false` are set so a push
fails instead of hanging on a prompt. Environment variables are already
limited to the nine names `run_env.opencode_env` builds.

Known gap: the account's OpenCode login store (provider API keys) must stay
readable. A run could read and send its own provider key. Fixing that needs
a credential broker (the `box` model) and is not in this change.

## D4. Fail closed

`sandbox_argv()` returns `None` when bwrap is missing or a one-off probe
(`bwrap --ro-bind / / true`) fails. `run_opencode` then returns
`sandbox-unavailable` without starting the model. The probe result is cached
per process. The instance switch can turn the sandbox off only explicitly,
and the doctor reports it off (green while the default is off, so a fresh
install stays green; amber once the default flips).

## D5. Canary inside the box

`gate_live` runs its scripted push through the same wrapper. A canary that
passes outside the sandbox proves nothing about the process inside it
(different mounts may hide the gate's policy file).

## D6. Rollout

Behind `services.sandbox.headless`: off while dev tasks and routines are
replayed under it, then on by default. Interactive sessions are a separate,
later change: the server is long-lived and hosts every session, so one
sandbox would have to cover all of them.
