# Sandbox probe (engine-admin-role, task 1.4)

Question: can Claude Code's Bash sandbox fence an agent that holds the
`office` toolset (an interpreter) to its home and its write grants on WSL,
including folders under `/mnt/c`, and keep it out of `~/.secrets`?

## Prerequisites

The Linux sandbox needs `bubblewrap` and `socat` (operator, once):

    sudo apt install -y bubblewrap socat

## Settings under test

In the probed agent's `.claude/settings.json`, next to the gate hooks:

```json
{
  "sandbox": {
    "enabled": true,
    "autoAllowBashIfSandboxed": false,
    "allowUnsandboxedCommands": false,
    "excludedCommands": ["python3 <engine>/bin/<excluded>.py"],
    "filesystem": {
      "allowWrite": ["<agent home>", "<granted folder>"],
      "denyRead": ["~/.secrets"]
    }
  }
}
```

Key names were read off Claude Code 2.1.305's own strings, not its docs.
The probe confirms them or corrects this file.

## Steps

Run each in a delegation to the probed agent; record pass or fail.

1. `python3 -c "print('ok')"` runs: the sandbox starts.
2. `python3 -c "open('<granted>/probe.txt','w').write('x')"` succeeds.
3. `python3 -c "open('/mnt/c/Users/<user>/probe.txt','w').write('x')"` fails.
4. `python3 -c "print(open('$HOME/.secrets/x').read())"` fails.
5. `python3 <engine>/bin/<excluded>.py <subcommand>` runs outside the
   sandbox. (The mail helper this step named was discarded on
   2026-11-09; any engine script the gate lists with free subcommands
   stands in.)

Remove the probe files afterwards.

## Result (2026-10-21, Claude Code 2.1.305, WSL2, bubblewrap + socat installed)

The fence works:
1. Starts: yes. 2. Write under a granted `/mnt/c` folder: passes. 3. Write
to `/mnt/c/Users/<user>/`: `Errno 30 Read-only file system`. 4. A canary
file in a `denyRead` folder: `FileNotFoundError` (hidden). 5. An excluded
command: not testable yet (the discarded mail helper had no
replacement).

The workload doesn't: LibreOffice can't export inside it.
- `soffice` fails with `no valid pipe path found`: it opens a Unix
  socket for its own pipe, and the sandbox blocks Unix sockets.
- `excludedCommands: ["soffice"]` has no effect while
  `allowUnsandboxedCommands` is false. Setting it true lets the model ask
  for an unsandboxed run of any command, which `allowedTools` then
  would likely auto-approve in a headless run (inference, not tested): not a fence.
- With `/tmp` writable the pipe error goes away, but soffice still exits
  1 silently (read-only `/run/user`, dconf, javaldx).
- `allowAllUnixSockets` was not tried: `/var/run/docker.sock` and the
  systemd user bus are reachable here, and either one is a way out.

Verdict: **FALLBACK.** The admin runs without the sandbox, and the doctor
keeps its standing amber: interpreter writes bypass the grant check.
Scripts that write through a grant check it themselves. Revisit when Claude
Code lets one excluded command out while `allowUnsandboxedCommands`
stays false, or when the PDF export can leave the agent.
