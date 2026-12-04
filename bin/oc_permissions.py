# ----------------------------------------------------------------------------
#  FILE     oc_permissions.py
#  PURPOSE  Map a roster agent's allowed tools to OpenCode permission rules.
#  PART OF  retinue
#  CREATED  2026-11-19
# ----------------------------------------------------------------------------
#  WHY      A Claude Code run is held to the roster's allow-list by the
#           harness itself. An OpenCode run allows everything unless its
#           agent's rules say otherwise, so the allow-list must become rules.
#  READ     Pure: tools, MCP server names and folders in, rules out. The
#           same table answers "can an OpenCode run reach this tool?", which
#           the provider-policy checker and the doctor ask.
#  READ     Rules are OpenCode V2's ordered list, last match wins. The first
#           rule denies everything; every later rule is an allow, or a deny
#           that narrows an allow. `ask` is never written: a headless run
#           would hang on it.
#  GOTCHA   Shell resources are raw command text; OpenCode does not expand
#           `~` in them. A roster prefix written with `~/` is allowed in both
#           spellings, the tilde one and the expanded one.
# ----------------------------------------------------------------------------
"""Roster tools to OpenCode V2 permission rules, and their reachability."""

import os
import re
from collections.abc import Iterable, Mapping
from pathlib import Path

ALLOW = "allow"
DENY = "deny"
# The claude.ai connectors the engine knows an OpenCode MCP server for. A
# roster tool under the connector's prefix is reachable on OpenCode only when
# the agent's folder configures the server named here. The roster may also
# name the server directly (`mcp__<server>__<tool>`).
CONNECTOR_SERVERS = {
    "claude_ai_Atlassian_Rovo": "atlassian",
}
# Built-in roster tools: each maps to the OpenCode actions it allows, on any
# resource.
BUILTIN_ACTIONS = {
    "Read": ("read", "list"),
    "Grep": ("grep",),
    "Glob": ("glob",),
    "Write": ("edit",),
    "Edit": ("edit",),
    "MultiEdit": ("edit",),
    "WebSearch": ("websearch",),
    "WebFetch": ("webfetch",),
    "Skill": ("skill",),
}
_SCOPED = re.compile(r"^(?P<name>[A-Za-z]+)\((?P<inner>.*)\)$", re.DOTALL)
_MCP = re.compile(r"^mcp__(?P<server>.+?)__(?P<tool>.+)$")
_UNSUPPORTED = re.compile(r"[^A-Za-z0-9_-]")


def _rule(action: str, resource: str, effect: str) -> dict:
    return {"action": action, "resource": resource, "effect": effect}


# --[ 1. one tool ]------------------------------------------------------------
#
# A tool yields its allow rules, or None when no OpenCode run can reach it.
# None is what the checker reports; the run config simply leaves it denied.


def _shell_resources(inner: str, home: Path) -> list[str]:
    # `prefix:*` is Claude's prefix match; OpenCode's `prefix *` matches the
    # command alone and with arguments, on a word boundary.
    pattern = inner[:-2].rstrip() + " *" if inner.endswith(":*") else inner
    spellings = [pattern]
    if pattern.startswith("~/") or " ~/" in pattern:
        spellings.append(pattern.replace("~/", f"{home}/"))
    return spellings


def _webfetch_resources(inner: str) -> list[str]:
    if inner.startswith("domain:"):
        domain = inner.removeprefix("domain:")
        return [f"https://{domain}/*", f"http://{domain}/*"]
    return [inner]


def normalize_name(name: str) -> str:
    """A server or tool name as OpenCode spells it in `<server>_<tool>`."""
    return _UNSUPPORTED.sub("_", name)


def mcp_action(tool: str, servers: Iterable[str]) -> str | None:
    """The OpenCode action of a roster MCP tool, or None when unreachable.

    Args:
        tool: `mcp__<server>__<tool>` or `mcp__<server>__*`, where server is
            an OpenCode server name or a claude.ai connector the engine maps.
        servers: the MCP server names configured for the run's folder.

    Returns:
        `<server>_<tool>` (or `<server>_*`), normalized as OpenCode does.
    """
    match = _MCP.match(tool)
    if match is None:
        return None
    server = CONNECTOR_SERVERS.get(match["server"], match["server"])
    if server not in set(servers):
        return None
    name = match["tool"]
    suffix = "*" if name == "*" else normalize_name(name)
    return f"{normalize_name(server)}_{suffix}"


def tool_rules(tool: str, servers: Iterable[str], home: Path) -> list[dict] | None:
    """The allow rules one roster tool becomes, or None when unreachable.

    Args:
        tool: one roster tool entry, after toolset expansion.
        servers: the MCP server names configured for the run's folder.
        home: the operator's home, to expand `~/` in shell prefixes.
    """
    if tool in BUILTIN_ACTIONS:
        return [_rule(action, "*", ALLOW) for action in BUILTIN_ACTIONS[tool]]
    if tool == "Bash":
        return [_rule("shell", "*", ALLOW)]
    if tool.startswith("mcp__"):
        action = mcp_action(tool, servers)
        return None if action is None else [_rule(action, "*", ALLOW)]
    scoped = _SCOPED.match(tool)
    if scoped is None:
        return None
    name, inner = scoped["name"], scoped["inner"].strip()
    if not inner:
        return None
    if name == "Bash":
        return [_rule("shell", r, ALLOW) for r in _shell_resources(inner, home)]
    if name == "WebFetch":
        return [_rule("webfetch", r, ALLOW) for r in _webfetch_resources(inner)]
    if name == "Skill":
        return [_rule("skill", inner, ALLOW)]
    return None


def unreachable_tools(
    tools: Iterable[str], servers: Iterable[str], home: Path | None = None
) -> list[str]:
    """The roster tools no OpenCode run in this folder can reach, in order."""
    known = tuple(servers)
    base = home or Path.home()
    return [tool for tool in tools if tool_rules(tool, known, base) is None]


# --[ 2. folders ]------------------------------------------------------------
#
# A path outside the run's folder is checked against `external_directory`
# first. Granted folders are allowed in full. Folders a run needs only to
# read (the engine scripts its shell rules name, the targets of its skill
# links) are allowed as folders and denied for edits.


#
# GOTCHA  OpenCode checks an outside *file* against its parent folder
#         (`<parent>/*`), never the file itself. A read-only file therefore
#         opens its parent, which is then closed again for read, list and
#         edit, and only the file is reopened for read. Folders the run may
#         reach that sit inside such a parent are reopened after it. Grep
#         and glob name a pattern, not a path, so they are not narrowed.

_FILE_CLOSED = ("read", "list", "edit")


def _boundary(folder: Path) -> str:
    return f"{folder}/*"


def _inside(folder: Path, parents: Iterable[Path]) -> bool:
    return any(folder == p or p in folder.parents for p in parents)


def script_dirs(tools: Iterable[str], home: Path) -> list[Path]:
    """The folders of absolute script paths named in shell prefixes."""
    found: list[Path] = []
    for tool in tools:
        scoped = _SCOPED.match(tool)
        if scoped is None or scoped["name"] != "Bash":
            continue
        for word in scoped["inner"].removesuffix(":*").split():
            if word.startswith("~/"):
                word = f"{home}/{word[2:]}"
            if word.startswith("/") and word.endswith(".py"):
                folder = Path(os.path.normpath(word)).parent
                if folder not in found:
                    found.append(folder)
    return found


def folder_rules(granted: Iterable[Path], read_only: Iterable[Path] = ()) -> list[dict]:
    """Rules for folders outside the run's own: deny all, then allow these.

    Args:
        granted: folders the agent's write grants name for this run.
        read_only: folders or single files the run may read but never edit.
    """
    granted = tuple(granted)
    files = [p for p in read_only if p.is_file() and p not in granted]
    folders = [p for p in read_only if not p.is_file() and p not in granted]
    parents: list[Path] = []
    for path in files:
        if path.parent not in parents:
            parents.append(path.parent)
    rules = [_rule("external_directory", "*", DENY)]
    for parent in parents:
        rules.append(_rule("external_directory", _boundary(parent), ALLOW))
        rules += [_rule(action, _boundary(parent), DENY) for action in _FILE_CLOSED]
    for folder in granted:
        rules.append(_rule("external_directory", _boundary(folder), ALLOW))
        if _inside(folder, parents):
            rules += [
                _rule(action, _boundary(folder), ALLOW) for action in _FILE_CLOSED
            ]
    for folder in folders:
        rules.append(_rule("external_directory", _boundary(folder), ALLOW))
        if _inside(folder, parents):
            rules += [
                _rule(action, _boundary(folder), ALLOW) for action in ("read", "list")
            ]
        rules.append(_rule("edit", _boundary(folder), DENY))
    for path in files:
        rules.append(_rule("read", str(path), ALLOW))
    return rules


# --[ 3. the whole set ]-------------------------------------------------------


def permission_rules(
    tools: Iterable[str],
    servers: Iterable[str],
    granted: Iterable[Path] = (),
    read_only: Iterable[Path] = (),
    home: Path | None = None,
) -> list[dict]:
    """The ordered rule list of one OpenCode run.

    Args:
        tools: the agent's allowed tools, with the always-allowed mailbox
            and knowledge entries already added by the caller.
        servers: the MCP server names configured for the run's folder.
        granted: folders the run's write grants name.
        read_only: other folders the run may reach for reading only.
        home: the operator's home, to expand `~/` in shell prefixes.

    Returns:
        Deny everything first, then each reachable tool's allows, then the
        folder rules. No rule ever asks.
    """
    base = home or Path.home()
    known = tuple(servers)
    listed = tuple(tools)
    rules = [_rule("*", "*", DENY)]
    for tool in listed:
        for rule in tool_rules(tool, known, base) or []:
            if rule not in rules:
                rules.append(rule)
    folders = [
        *read_only,
        *(d for d in script_dirs(listed, base) if d not in read_only),
    ]
    rules += folder_rules(tuple(granted), folders)
    return rules


def server_names(block: Mapping) -> list[str]:
    """The enabled server names of an `mcp.servers` mapping."""
    return [
        name
        for name, server in block.items()
        if isinstance(server, Mapping)
        and not server.get("disabled")
        and server.get("enabled") is not False
    ]
