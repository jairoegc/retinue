"""Doctor area `tracker`: is each org's tracker declared and usable (task-tracker)?

A hosted tracker (Linear) needs the operator's recorded approval before any
server is configured for the org. Reads the declaration, the org root's
`opencode.json` (is the Linear server there?) and, for a capped plan, the
issue count a fetcher left in `tracker-counts.json` under the state root.
GOTCHA: no network here. A count older than a day is reported as stale, not
refreshed; OAuth state lives in OpenCode and is not inspected.
"""

import json

from .core import AMBER, GREEN, RED, Context, Result, state_root

AREA = "tracker"
COUNTS = "tracker-counts.json"
CAP_AMBER = 0.8
LINEAR_MCP = "linear"


def has_linear_server(root) -> bool:
    """True when the org root's opencode.json declares a Linear MCP server."""
    try:
        config = json.loads((root / "opencode.json").read_text())
    except (OSError, ValueError):
        return False
    servers = config.get("mcp") if isinstance(config, dict) else None
    return isinstance(servers, dict) and any(
        LINEAR_MCP in name.lower() or LINEAR_MCP in json.dumps(value).lower()
        for name, value in servers.items()
    )


def read_counts(ctx: Context) -> dict:
    try:
        data = json.loads((state_root(ctx) / COUNTS).read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def check_tracker(ctx: Context) -> list:
    loaded = ctx.loaded
    results = []
    counts = read_counts(ctx)
    for org in loaded.data["orgs"]:
        declared = loaded.declared_tracker(org)
        if declared is None:
            continue
        kind = declared["kind"]
        if kind == "jira":
            results.append(Result(AREA, GREEN, f"{org}: jira, {declared['workspace']}"))
            continue
        if loaded.tracker(org) is None:
            results.append(
                Result(
                    AREA,
                    RED,
                    f"{org}: linear declared without the operator's approval",
                    fix=f"record orgs.{org}.tracker.approved ({{by, on}}) by hand, "
                    "or remove the declaration",
                )
            )
            continue
        root = loaded.repo_root() / org
        if not has_linear_server(root):
            results.append(
                Result(
                    AREA,
                    AMBER,
                    f"{org}: approved, but no Linear server in {root / 'opencode.json'}",
                    fix="add the Linear MCP server there (the operator's file), "
                    "then `opencode mcp auth`",
                )
            )
            continue
        results.append(Result(AREA, GREEN, f"{org}: linear, {declared['workspace']}"))
        seen = counts.get(org)
        if isinstance(seen, dict) and seen.get("cap"):
            issues, cap = seen.get("issues", 0), seen["cap"]
            if issues >= cap * CAP_AMBER:
                results.append(
                    Result(
                        AREA,
                        AMBER,
                        f"{org}: {issues} of {cap} issues on the free plan",
                        fix="archive closed issues or move the workspace to a paid plan",
                    )
                )
    return results
