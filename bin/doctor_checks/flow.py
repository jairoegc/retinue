"""Doctor area `flow`: what the work item flow cannot see (work-item-flow).

Malformed `workflow` settings already fail the instance load. This reads, for
each roster repo of an org that declares a flow and a tracker: the declared
guide (is it there) and the open OpenSpec changes that name no item. An item
is optional to fix, so those are a note.
"""

import re
from pathlib import Path

from .core import AMBER, GREEN, Context, Result, agents

AREA = "flow"
KEYED_CHANGE_RE = re.compile(r"^[a-z][a-z0-9]{1,9}-[1-9][0-9]*-")


def unkeyed_changes(repo: Path) -> list[str]:
    folder = repo / "openspec" / "changes"
    if not folder.is_dir():
        return []
    return sorted(
        path.name
        for path in folder.iterdir()
        if path.is_dir()
        and path.name != "archive"
        and not KEYED_CHANGE_RE.match(path.name)
    )


def check_flow(ctx: Context) -> list:
    loaded = ctx.loaded
    results = []
    homes = {
        Path(a["home"]).expanduser().resolve(): a.get("org")
        for a in agents(ctx).values()
        if a.get("home")
    }
    for org, record in loaded.data["orgs"].items():
        settings = (record or {}).get("workflow")
        if not settings:
            continue
        guide = settings.get("guide")
        if guide and not (loaded.repo_root() / org / Path(guide).expanduser()).exists():
            results.append(
                Result(
                    AREA,
                    AMBER,
                    f"{org}: the workflow guide {guide} does not exist",
                    fix=f"correct orgs.{org}.workflow.guide in instance.json",
                )
            )
        if loaded.declared_tracker(org) is None:
            continue
        for home, owner in homes.items():
            names = unkeyed_changes(home) if owner == org else []
            if names:
                results.append(
                    Result(
                        AREA,
                        GREEN,
                        f"{org}: note, open changes with no item in {home.name}: "
                        f"{', '.join(names)}",
                    )
                )
    return results or [Result(AREA, GREEN, "nothing to report")]
