# ----------------------------------------------------------------------------
#  FILE     twg.py
#  PURPOSE  Judge a Teamwork Graph CLI (`twg`) call: read, or external write.
#  PART OF  retinue
#  CREATED  2026-11-26
# ----------------------------------------------------------------------------
#  READ     `twg help-map --all -o json` labels every command: plain is a
#           read, `*` writes, `?` is unknown. The gate trusts that label and
#           nothing else; an unknown, unlabelled or unmatched command writes.
#  READ     The map is cached in TWG_MAP_FILE, keyed by the binary's resolved
#           path, size and mtime, so an upgrade rebuilds it on the next call.
#  GOTCHA   No map (twg missing, help-map failing or changing shape) means
#           every call but help, version and local diagnostics is gated.
#  GOTCHA   Commander option-arguments are greedy: `--summary --help` sets
#           the summary. A help flag is free only after a bare command path.
# ----------------------------------------------------------------------------

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from common import TWG_MAP_FILE

PROGRAM = "twg"
BUILD_TIMEOUT_SECONDS = 5
HELP_FLAGS = {"--help", "-h", "--version", "-V"}
# Local checks: no Atlassian content, safe from any session.
LOCAL_DIAGNOSTICS = {"doctor", "help-map", "whoami", "help"}
# Global options that take a value (twg --help, 1.4.4).
VALUE_OPTIONS = {
    "-u", "--user", "-s", "--site", "-p", "--profile", "-o", "--output",
    "--api-version", "--timeout-ms", "--agent-fields", "--select",
    "--output-shape", "--output-file", "--mode",
}  # fmt: skip
# --output-summary takes an optional level.
SUMMARY_OPTION = "--output-summary"
SUMMARY_LEVELS = {"none", "stats", "auto", "inline"}
MARKS = {"": "read", "*": "write", "?": "unknown"}
COMMAND_NAME = re.compile(r"^([a-z0-9][a-z0-9-]*)([*?]?)(?:\s*\(([^)]*)\))?$")


def is_twg(program: str) -> bool:
    return Path(program).name == PROGRAM


# --[ 1. the map ]------------------------------------------------------------


def parse_map(data) -> dict | None:
    """`{command path: read|write|unknown}` from help-map JSON, or None.

    Entries are `{path, access}` or `{path, commands: [name, ...]}`, a name
    carrying a `*`/`?` mark and `(alias, ...)`. `(top level)` is the root.
    Anything else in that shape makes the whole map unusable.
    """
    if not isinstance(data, dict) or not isinstance(data.get("sections"), list):
        return None
    paths: dict = {}

    def put(words: list, access: str) -> None:
        key = " ".join(words)
        # Listed twice: the stricter label wins.
        if paths.get(key, "read") == "read":
            paths[key] = access

    for section in data["sections"]:
        entries = section.get("entries") if isinstance(section, dict) else None
        if not isinstance(entries, list):
            return None
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
                return None
            base = [] if entry["path"].startswith("(") else entry["path"].split()
            if "access" in entry:
                access = entry["access"]
                put(base, access if access in ("read", "write") else "unknown")
            names = entry.get("commands", [])
            if not isinstance(names, list):
                return None
            for name in names:
                found = COMMAND_NAME.match(name) if isinstance(name, str) else None
                if found is None:
                    return None
                access = MARKS[found.group(2)]
                aliases = [a.strip() for a in (found.group(3) or "").split(",")]
                for word in [found.group(1), *(a for a in aliases if a)]:
                    put([*base, word], access)
    paths.pop("", None)
    return paths or None


def resolve_binary(program: str) -> Path | None:
    if "/" in program:
        candidate = Path(os.path.expanduser(program))
    else:
        found = shutil.which(program)
        if found is None:
            return None
        candidate = Path(found)
    try:
        resolved = candidate.resolve()
        return resolved if resolved.is_file() else None
    except (OSError, RuntimeError):
        return None


def build_map(binary: Path) -> dict | None:
    try:
        done = subprocess.run(
            [str(binary), "help-map", "--all", "-o", "json"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            text=True,
            timeout=BUILD_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    text = done.stdout
    start = text.find("{")
    try:
        return parse_map(json.loads(text[start:])) if start >= 0 else None
    except ValueError:
        return None


def load_map(program: str) -> dict | None:
    """The map for the `twg` this word runs, from cache or freshly built."""
    binary = resolve_binary(program)
    if binary is None:
        return None
    try:
        stat = binary.stat()
    except OSError:
        return None
    key = {"binary": str(binary), "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
    try:
        cached = json.loads(TWG_MAP_FILE.read_text())
        if all(cached.get(k) == v for k, v in key.items()):
            paths = cached.get("paths")
            if isinstance(paths, dict) and paths:
                return paths
    except (OSError, ValueError, AttributeError):
        pass
    paths = build_map(binary)
    if paths is not None:
        save_map({**key, "paths": paths})
    return paths


def save_map(record: dict) -> None:
    # Atomic; a failed write only costs a rebuild next time.
    try:
        TWG_MAP_FILE.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=TWG_MAP_FILE.parent, prefix=".twg-map.")
        with os.fdopen(fd, "w") as handle:
            json.dump(record, handle)
        os.replace(tmp, TWG_MAP_FILE)
    except OSError:
        pass


# --[ 2. the command ]--------------------------------------------------------


def command_path(args: list) -> list:
    """The positional words of a call, global options and their values left out.

    An option the gate doesn't know may leave its value among the words; that
    only breaks the match, and an unmatched call is gated.
    """
    words = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg.startswith("-") and arg != "-":
            if "=" in arg:
                index += 1
            elif arg in VALUE_OPTIONS:
                index += 2
            elif arg == SUMMARY_OPTION:
                has_level = index + 1 < len(args) and args[index + 1] in SUMMARY_LEVELS
                index += 2 if has_level else 1
            else:
                index += 1
        else:
            words.append(arg)
            index += 1
    return words


def is_namespace(words: list, paths: dict) -> bool:
    prefix = " ".join(words) + " "
    return any(path.startswith(prefix) for path in paths)


def is_diagnostic(args: list) -> bool:
    """Help, version or a local check: free everywhere, map or no map."""
    if not args or args in (["--help"], ["-h"], ["--version"], ["-V"]):
        return True
    words = command_path(args)
    return bool(words) and words[0] in LOCAL_DIAGNOSTICS


def writes(program: str, args: list) -> bool:
    """Whether a `twg` call needs the operator's approval."""
    if is_diagnostic(args):
        return False
    paths = load_map(program)
    if paths is None:
        return True
    # `twg <path...> --help` prints help, but only when nothing but the
    # command path precedes the flag (option-arguments are greedy).
    if args[-1] in HELP_FLAGS and all(not a.startswith("-") for a in args[:-1]):
        head = args[:-1]
        if " ".join(head) in paths or is_namespace(head, paths):
            return False
    words = command_path(args)
    for size in range(len(words), 0, -1):
        access = paths.get(" ".join(words[:size]))
        if access is not None:
            return access != "read"
    # A bare namespace prints its help.
    return not (words and is_namespace(words, paths))


def target(args: list) -> str:
    """The pending-record kind for a gated call: its product, roughly."""
    words = command_path(args)
    first = words[0] if words else ""
    return first if first in ("jira", "confluence") else "atlassian"
