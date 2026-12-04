# ----------------------------------------------------------------------------
#  FILE     guard_secrets.py
#  PURPOSE  PreToolUse hook: block tool calls that touch or carry secrets.
#  PART OF  retinue
#  CREATED  2026-10-16
# ----------------------------------------------------------------------------
#  READ     Install with matcher "*": it must see every tool, MCP included.
#  GOTCHA   Pattern matching, not a sandbox. A Bash command that builds the
#           path at runtime (variables, base64) gets past it.
#  GOTCHA   Needs no policy; it asks only for the gate's display name and
#           its extra paths, which never fail. A broken policy must not
#           block every tool.
# ----------------------------------------------------------------------------

import os
import re
import shlex
from pathlib import Path

from common import (
    APPROVALS_DIR,
    FILE_TOOLS,
    PENDING_DIR,
    SEGMENTS,
    TWG_MAP_FILE,
    command_of,
    delegated,
    display_names,
    file_targets,
    iter_strings,
    policy_or_none,
    run_guard,
)
from guard_write_grants import shell_targets
from policy import default_policy_path, policy_path

# --[ 1. what counts as a secret ]--------------------------------------------
#
# Path patterns apply only to fields that name files or run commands, so
# code being edited that mentions `obj.key` is not mistaken for a key file.
# Token patterns apply to every string the tool receives.

PATH_FIELDS = ("file_path", "path", "notebook_path", "command")
# Matched as text so `~/...`, `$HOME/...` and absolute forms all count.
APPROVALS_TAIL = "/".join(APPROVALS_DIR.parts[-2:])
PENDING_TAIL = "/".join(PENDING_DIR.parts[-2:])
FRONT_END_HINT = " A front-end holds the server password; sessions never read it."


# Readable subtree of a front-end folder: T3 Code keeps uploaded files in
# `<home>/userdata/attachments` (`dev` for a dev server); the password,
# login and service env sit elsewhere in the folder.
FRONT_END_OPEN = {".t3": r"/(?:userdata|dev)/attachments"}


def store_pattern(folder: str) -> re.Pattern:
    """A home folder named on a path boundary: `~/.t3`, `$HOME/.t3/x`,
    `/opt/u/.t3`; not `notes.t3.md` or `/tmp/x.t3`."""
    stop = r"[\s'\"`;|&)}]"
    head = r"(?<![\w.-])" + re.escape(folder)
    after = rf"(?=/|$|{stop})"
    tail = FRONT_END_OPEN.get(folder)
    if tail is None:
        return re.compile(head + after)
    # The one readable subtree (uploaded files): plain names only, no `..`,
    # glob or variable, and the path must end there. Any other mention of the
    # folder, in the same line or not, still matches.
    seg = rf"/(?!\.\.?(?:/|{stop}|$))[\w.@%+=,-]+"
    allowed = rf"(?:{tail})(?:{seg})*/?(?=$|{stop})"
    return re.compile(head + rf"(?!{allowed})" + after)


def front_end_stores(found) -> dict:
    """{label: home-relative folder} of the front-ends the policy names."""
    return dict(found.data.get("front_end_stores", {})) if found else {}


def refused_programs(found) -> dict:
    """{program: what it is} for the host CLIs the policy refuses."""
    return dict(found.data.get("refused_programs", {})) if found else {}


def policy_pattern() -> re.Pattern:
    # The policy in use and the default one: an override must not leave the
    # default file, which a later session without the override reads, open.
    tails = {"/".join(p.parts[-2:]) for p in (policy_path(), default_policy_path())}
    return re.compile("|".join(re.escape(t) for t in sorted(tails)))


def denied_paths(gate: str, found=None) -> dict:
    """Label -> pattern, in the order they are tried.

    Front-end stores from the policy come first, then the built-in stores
    and the gate's own state, then the policy's protected paths, then the
    built-in patterns. The order only decides which label a value matching
    two of them gets.
    """
    extra = found.data.get("protected", []) if found else []
    return {
        # Front-end stores: server password, owner login, service env.
        **{
            label: store_pattern(folder)
            for label, folder in front_end_stores(found).items()
        },
        "the ~/.secrets store": re.compile(r"\.secrets(/|\b)"),
        # Only the operator's own prompt may create approval markers.
        f"{gate}'s approval markers": re.compile(re.escape(APPROVALS_TAIL)),
        # A forged record only alarms a pet, but it is the gate's state.
        f"{gate}'s pending drafts": re.compile(re.escape(PENDING_TAIL)),
        # The policy decides who may write what: only its generator writes it.
        f"{gate}'s policy": policy_pattern(),
        **{entry["label"]: re.compile(entry["pattern"]) for entry in extra},
        # The twg read/write map: an edited map would free a write.
        f"{gate}'s twg command map": re.compile(re.escape(TWG_MAP_FILE.name)),
        # self, a pid, or a shell variable / substitution standing in for one.
        # cpuinfo, meminfo, <pid>/status and self/cmdline do not match.
        "a process environment": re.compile(r"/proc/(\$\([^)]*\)|[^\s/]+)/environ\b"),
        "the server password variable": re.compile(r"OPENCODE_SERVER_PASSWORD"),
        # .env, .env.local; not .envrc, .venv, os.environ or .env.example.
        "a .env file": re.compile(
            r"(?<![\w.])\.env(?!\.(example|sample|template)\b)(\.[\w-]+)?(?!\w)"
        ),
        "a private key file": re.compile(
            r"\b(id_rsa|id_ecdsa|id_ed25519)\b|[\w-]\.(pem|key|p12|pfx)\b(?![\w(])"
        ),
    }


# A shell line that only names .env (say, to append it to .gitignore) is
# blocked too: the same rule must stop `cat .env >> .gitignore`. Point at
# the safe path instead of loosening the rule.
HINTS = {
    "a .env file": (
        " To list it in an ignore file, edit that file with the Edit or "
        "Write tool, which never reads it."
    ),
}

HINTS.update(
    {
        "a process environment": (
            " Process settings carry credentials; read the one setting you"
            " need from its config file instead."
        ),
        "the server password variable": (
            " The launcher sets the password; sessions never read it."
        ),
    }
)


def hint(label: str, found) -> str:
    for entry in found.data.get("protected", []) if found else []:
        if entry["label"] == label:
            return entry.get("hint", "")
    if label in front_end_stores(found):
        return FRONT_END_HINT
    return HINTS.get(label, "")


TOKEN_PATTERNS = {
    "a private key block": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "an AWS access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "a GitHub token": re.compile(
        r"\b(gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})"
    ),
    "a Slack token": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    "an Anthropic API key": re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}"),
    "an sk- API key": re.compile(r"\bsk-[A-Za-z0-9]{32,}"),
    "a Google API key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "a JWT": re.compile(r"\beyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{10,}"),
    # Quoted literal of 8+ chars; empty or short placeholders pass.
    "a hardcoded credential": re.compile(
        r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key)\b[\"']?\s*[:=]\s*"
        r"[\"'][^\"'\s]{8,}[\"']"
    ),
}

# --[ 2. grants record ]------------------------------------------------------
#
# Readable by anyone (the doctor and agents list it), written only by
# bin/grant.py behind an approval. A file tool or a shell redirect would
# skip that approval, so both are denied here.


def writes_grants_record(event: dict, found) -> bool:
    record = found.grants_file() if found else None
    if record is None:
        return False
    tool_name = event.get("tool_name", "")
    tool_input = event.get("tool_input") or {}
    cwd = Path(event.get("cwd") or os.getcwd())
    if tool_name in FILE_TOOLS:
        named = file_targets(tool_input)
        return any((cwd / Path(raw).expanduser()).resolve() == record for raw in named)
    if tool_name == "Bash":
        command = tool_input.get("command", "")
        if record.name not in command:
            return False
        targets = shell_targets(command, cwd)
        return targets is None or any(t.resolve() == record for t in targets)
    return False


# --[ 3. mailbox command ]----------------------------------------------------
#
# bin/mailbox.py takes its sender from the run, and `api` trusts the folder
# the plugin reports. From a shell, only two uses are safe: a delegated run's
# `post` (the run's own env names the agent) and the orchestrator's
# `threads` / `show` and the operator's `close` / `sweep`. Anything else, or a line the guard can't read
# as one plain call, is refused.

MAILBOX_NAME = re.compile(r"\bmailbox\.py\b")
INTERPRETERS = {"python3", "python"}
MAILBOX_USE = (
    " Run it alone as `python3 bin/mailbox.py post|threads|show|close|sweep ...`, with no"
    " pipes, redirects, substitutions or variables."
)


# A line that names the script but could not run it (grep, git diff, ruff,
# sed -n) is left alone; one that holds an interpreter or launcher, or
# starts a command with the script, gets the strict check.
RUNNERS = re.compile(
    r"\b(python[\d.]*|uv|uvx|pipx|env|exec|xargs|nohup|timeout|sh|bash|zsh|"
    r"source|eval|watch|nice|sudo|systemd-run)\b|(^|[;&|(]\s*)\S*mailbox\.py\b"
)


def runs_something(command: str) -> bool:
    return bool(RUNNERS.search(command))


def plain_words(command: str) -> list | None:
    """The words of one plain command, or None if the line does more."""
    if "`" in command or "$" in command:
        return None
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError:
        return None
    operators = set(lexer.punctuation_chars)
    if any(word and set(word) <= operators for word in words):
        return None
    return words


def mailbox_refusal(event: dict, gate: str, found) -> str | None:
    if event.get("tool_name") != "Bash":
        return None
    command = command_of(event.get("tool_input") or {})
    if not MAILBOX_NAME.search(command) or not runs_something(command):
        return None
    words = plain_words(command)
    if words and Path(words[0]).name in INTERPRETERS:
        words = words[1:]
    cwd = Path(event.get("cwd") or os.getcwd())
    addon = found.addon("mailbox") if found else None
    if addon is None:
        return f"{gate}: blocked, no gate policy, so no mailbox."
    script = Path(addon["script"]).expanduser().resolve()
    if not words or (cwd / Path(words[0]).expanduser()).resolve() != script:
        return f"{gate}: blocked, the mailbox command is not run that way.{MAILBOX_USE}"
    sub = words[1] if len(words) > 1 else ""
    if sub == "post":
        if delegated(found):
            return None
        return (
            f"{gate}: blocked, `mailbox.py post` is for delegated runs. A session"
            f" posts with the {found.tool('message')} tool."
        )
    if sub in ("threads", "show", "close", "sweep"):
        project_dir = Path(os.environ.get("CLAUDE_PROJECT_DIR") or cwd)
        if found.agent_for_dir(project_dir) == found.orchestrator:
            return None
        return (
            f"{gate}: blocked, the mailbox's `{sub}` is the operator's view, run"
            " from the orchestrator's folder."
        )
    return f"{gate}: blocked, `mailbox.py {sub}` is not run from a shell."


# --[ 4. front-end CLIs ]-----------------------------------------------------
#
# A front-end's host CLI runs with the owner login: it could open, steer or
# read any thread, an agent's own included. Refused, never drafted: no
# one-off approval makes that safe. Retinue's scripts call it outside tool
# calls. Matched per segment, after substitutions are split out, through
# wrappers (env, sudo, timeout ...), package runners and `sh -c`.

WRAPPERS = {
    "env",
    "sudo",
    "nohup",
    "exec",
    "command",
    "nice",
    "time",
    "timeout",
    "stdbuf",
}
RUNNERS_PKG = {"npx", "bunx", "pnpx"}
RUNNERS_SUB = {("pnpm", "dlx"), ("yarn", "dlx"), ("npm", "exec"), ("bun", "x")}
SHELLS = {"sh", "bash", "zsh", "dash"}
SUBSTITUTION = re.compile(r"\$\(|`|\(|\)")
ASSIGNMENT = re.compile(r"^[A-Za-z_]\w*=")


def package_name(word: str) -> str:
    name = word.split("@", 1)[0] if not word.startswith("@") else word
    return Path(name).name


def segment_words(segment: str) -> list:
    try:
        return shlex.split(segment)
    except ValueError:
        return segment.split()


def refused_in_words(words: list, refused: dict, depth: int = 0) -> str | None:
    while words and (ASSIGNMENT.match(words[0]) or words[0] in WRAPPERS):
        words = words[1:]
        # Option words and a timeout's duration after a wrapper.
        while words and (words[0].startswith("-") or words[0][:1].isdigit()):
            words = words[1:]
    if not words:
        return None
    program = Path(words[0]).name
    if program in refused:
        return program
    rest = [w for w in words[1:] if not w.startswith("-")]
    if program in RUNNERS_PKG and rest and package_name(rest[0]) in refused:
        return package_name(rest[0])
    if (
        len(rest) > 1
        and (program, rest[0]) in RUNNERS_SUB
        and package_name(rest[1]) in refused
    ):
        return package_name(rest[1])
    if program in SHELLS and "-c" in words and depth < 3:
        script = words[words.index("-c") + 1 : words.index("-c") + 2]
        if script:
            return refused_program_in(script[0], refused, depth + 1)
    return None


# Text the shell never runs: single-quoted strings and the bodies of
# quoted heredocs (<<'EOF', <<"EOF", <<\EOF). Blanked before substitutions
# are split out, so a backtick in a commit message is not a command.
# A `sh -c '...'` script is code, so it stays.
SINGLE_QUOTED = re.compile(r"(?<!-c )'[^']*'")
QUOTED_HEREDOC = re.compile(
    r"<<-?\s*(?:'(\w+)'|\"(\w+)\"|\\(\w+))[^\n]*\n.*?^\s*(?:\1|\2|\3)\s*$",
    re.DOTALL | re.MULTILINE,
)


def literal_text_blanked(command: str) -> str:
    command = QUOTED_HEREDOC.sub("<<_\n", command)
    return SINGLE_QUOTED.sub("_", command)


def refused_program_in(command: str, refused: dict, depth: int = 0) -> str | None:
    if not refused:
        return None
    for segment in SEGMENTS.split(SUBSTITUTION.sub(";", literal_text_blanked(command))):
        found = refused_in_words(segment_words(segment.strip()), refused, depth)
        if found:
            return found
    return None


def program_refusal(event: dict, gate: str, policy) -> str | None:
    if event.get("tool_name") != "Bash":
        return None
    refused = refused_programs(policy)
    found = refused_program_in(command_of(event.get("tool_input") or {}), refused)
    if found is None:
        return None
    return (
        f"{gate}: blocked, `{found}` is {refused[found]}, which runs with"
        f" the owner login. Sessions open threads with the {policy.tool('spawn')}"
        " tool; the CLI is never run from a session."
    )


# --[ 5. check ]--------------------------------------------------------------


# --[ the operator's approve command ]-----------------------------------------
#
# `gate_cli.py approve` writes an approval marker, so no tool call may run
# it (D3), nor inline code that imports or calls the marker writer. A line
# that only names the files (git add, grep, pytest) passes; reading or
# editing them through file tools passes too.

# The command run (`gate_cli.py approve`, quoted or not) or the modules
# imported or called from inline code.
APPROVE_RUN = re.compile(r"\bgate_cli\.py[\"']?\s+[\"']?approve\b", re.IGNORECASE)
MARKER_CODE = re.compile(
    r"\b(import|from)\s+(record_approval|gate_cli)\b|\b(record_approvals|approve)\s*\("
)


def approve_refusal(event: dict, gate: str) -> str | None:
    if event.get("tool_name") != "Bash":
        return None
    command = command_of(event.get("tool_input") or {})
    if APPROVE_RUN.search(command):
        return (
            f"{gate}: blocked, only the operator approves, from their own terminal."
            " Show them the draft id and stop."
        )
    if MARKER_CODE.search(command) and re.search(r"record_approval|gate_cli", command):
        return f"{gate}: blocked, approval markers are written only by the gate's own hooks."
    return None


def find_secret(event: dict) -> str | None:
    gate, _ = display_names()
    # The secrets guard never fails on the policy: a broken one only costs
    # its extra paths, the grants record and the mailbox rule.
    found = policy_or_none()
    if writes_grants_record(event, found):
        via = found.data.get("grants", {}).get("via", "its own command")
        return f"{gate}: blocked, grants change only through {via}."
    refusal = (
        approve_refusal(event, gate)
        or mailbox_refusal(event, gate, found)
        or program_refusal(event, gate, found)
    )
    if refusal:
        return refusal
    tool_input = event.get("tool_input") or {}
    # A raw patch string has no fields; its headers are the file paths.
    if isinstance(tool_input, str):
        fields = [("file_path", path) for path in file_targets(tool_input)]
    else:
        fields = [(field, tool_input.get(field)) for field in PATH_FIELDS]
    for field, value in fields:
        if not isinstance(value, str):
            continue
        for label, pattern in denied_paths(gate, found).items():
            if pattern.search(value):
                return (
                    f"{gate}: blocked, `{field}` touches {label}.{hint(label, found)}"
                )
    for text in iter_strings(tool_input):
        for label, pattern in TOKEN_PATTERNS.items():
            if pattern.search(text):
                return f"{gate}: blocked, the tool input carries {label}."
    return None


if __name__ == "__main__":
    run_guard(find_secret)
