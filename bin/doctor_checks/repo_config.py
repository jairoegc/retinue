"""Doctor area `repo-config`: what a repo's own OpenCode config would run.

The engine drops every plugin a repo declares (run_env.pinned_plugins). A
local MCP server it declares still runs as its own process, with no card and
outside any box, so each one the operator has not named in `local_mcp` is
reported.
"""

import json
from pathlib import Path

from headless_opencode import _strip_jsonc

from .core import AMBER, GREEN, Context, Result, agents

AREA = "repo-config"
NAMES = ("opencode.json", "opencode.jsonc")


def config_files(ctx: Context) -> list:
    root = ctx.loaded.repo_root()
    folders = []
    for org in ctx.loaded.data["orgs"]:
        folders += [root / org, *(root / org).glob("*")]
    folders += [
        Path(a["home"]).expanduser() for a in agents(ctx).values() if a.get("home")
    ]
    found = set()
    for folder in folders:
        for base in (folder, folder / ".opencode"):
            found |= {(base / n).resolve() for n in NAMES if (base / n).is_file()}
    return sorted(found)


def local_servers(path: Path) -> list:
    """Names of the enabled local MCP servers the file declares.

    Raises:
        OSError, ValueError: the file cannot be read as JSON.
    """
    config = json.loads(_strip_jsonc(path.read_text()))
    mcp = config.get("mcp") if isinstance(config, dict) else None
    if not isinstance(mcp, dict):
        return []
    servers = mcp.get("servers", mcp)
    return sorted(
        name
        for name, entry in servers.items()
        if isinstance(entry, dict)
        and entry.get("type") == "local"
        and entry.get("enabled") is not False
        and not entry.get("disabled")
    )


def check_repo_config(ctx: Context) -> list:
    named = set(ctx.loaded.local_mcp())
    results = []
    for path in config_files(ctx):
        try:
            unnamed = [n for n in local_servers(path) if n not in named]
        except (OSError, ValueError) as exc:
            results.append(Result(AREA, AMBER, f"cannot read {path}: {exc}"))
            continue
        if unnamed:
            results.append(
                Result(
                    AREA,
                    AMBER,
                    f"{path} runs local MCP servers: {', '.join(unnamed)}",
                    fix="check the command; name it in instance.json `local_mcp` "
                    "if it is yours, else remove it",
                )
            )
    return results or [Result(AREA, GREEN, "no unnamed local MCP server")]
