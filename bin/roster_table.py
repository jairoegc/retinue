# ----------------------------------------------------------------------------
#  FILE     roster_table.py
#  PURPOSE  Render the orchestrator's roster table from roster.json, between
#           the markers of the instance's CLAUDE.md.
#  PART OF  retinue
# ----------------------------------------------------------------------------
#  WHY      The hand-kept table drifted: it listed 6 of 18 agents. The
#           roster is the only list of agents, so the table is generated.
#  READ     Only the text between the markers is ever written. Everything
#           else in CLAUDE.md is left byte for byte as it was.
#  GOTCHA   Developer agents (devtask roles) get one compact row per org,
#           never one row each: most have no description, and a row per
#           repo would only repeat the roster.
# ----------------------------------------------------------------------------
"""Render or check the roster table in an instance's CLAUDE.md.

Usage:
    python3 bin/roster_table.py <CLAUDE.md>            print the block
    python3 bin/roster_table.py <CLAUDE.md> --check    exit 1 if stale
    python3 bin/roster_table.py <CLAUDE.md> --write    rewrite the block

Exit code: 0 current (or written), 1 stale under --check, 2 cannot render.
"""

import argparse
import sys
from pathlib import Path

import instance

import roles

BEGIN = "<!-- roster:begin -->"
END = "<!-- roster:end -->"
HEADER = ("| Agent | Ask it for |", "|---|---|")
ROSTER = "roster.json"


class RosterTableError(Exception):
    """The table cannot be rendered, or its markers are wrong. Names the cause."""


def _cell(text: str) -> str:
    # One line, and a pipe inside a description must not split the row.
    return " ".join(text.split()).replace("|", "\\|")


def render_table(roster: dict, catalog: dict) -> str:
    """The markdown table for a roster, rows in roster order.

    Raises:
        RosterTableError: a non-developer agent has no description.
    """
    rows: list[str] = list(HEADER)
    compact: dict[str, int] = {}  # org -> index of its developer row in rows
    developers: dict[str, list[str]] = {}
    for agent_id, agent in roster["agents"].items():
        role = catalog[agent["role"]]
        if role.devtask:
            org = agent_id.partition("@")[2] or agent.get("org", "")
            if org not in compact:
                compact[org] = len(rows)
                rows.append("")  # filled in below, once the org's ids are known
                developers[org] = []
            developers[org].append(agent_id)
            continue
        description = _cell(agent.get("description") or "")
        if not description:
            raise RosterTableError(
                f"{agent_id} has no description in {ROSTER}: add one before rendering"
            )
        rows.append(f"| `{agent_id}` | {description} |")
    for org, index in compact.items():
        ids = ", ".join(f"`{agent_id}`" for agent_id in developers[org])
        rows[index] = (
            f"| Developers (`{org}`) | {ids}: repo work through `devtask.py start` |"
        )
    return "\n".join(rows)


def render_block(home: Path) -> str:
    """The marked block for the instance at `home`, markers included.

    Raises:
        RosterTableError: the roster cannot be read, or a row cannot render.
    """
    try:
        overrides = instance.overrides_at(home)
        catalog = instance.load_catalog(home, overrides)
        # Building the roster adds the roles agent repos carry (role_md).
        roster, _, _ = instance.build_roster(home / ROSTER, overrides, catalog)
    except (instance.InstanceError, roles.RoleError) as exc:
        raise RosterTableError(str(exc)) from exc
    return f"{BEGIN}\n{render_table(roster, catalog)}\n{END}"


def splice(text: str, block: str) -> str:
    """Replace the marked block in `text`; everything outside it is kept.

    Raises:
        RosterTableError: a marker is missing, repeated, or out of order.
    """
    if text.count(BEGIN) != 1 or text.count(END) != 1:
        raise RosterTableError(
            f"CLAUDE.md needs exactly one {BEGIN} and one {END} pair"
        )
    start = text.index(BEGIN)
    stop = text.index(END)
    if stop < start:
        raise RosterTableError(f"{END} comes before {BEGIN}")
    return text[:start] + block + text[stop + len(END) :]


def state(claude_md: Path) -> str:
    """'current', 'stale' or 'missing' for the block in `claude_md`.

    'missing' means the file is absent or has no markers. Read-only.

    Raises:
        RosterTableError: the roster cannot be rendered, or the markers are
            malformed (the same causes as render and splice).
    """
    block = render_block(claude_md.parent)
    try:
        text = claude_md.read_text(encoding="utf-8")
    except FileNotFoundError:
        return "missing"
    except (OSError, UnicodeDecodeError) as exc:
        raise RosterTableError(f"cannot read {claude_md}: {exc}") from exc
    if BEGIN not in text and END not in text:
        return "missing"
    return "current" if splice(text, block) == text else "stale"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render the roster table.")
    parser.add_argument("claude_md", type=Path, help="the instance's CLAUDE.md")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="exit 1 if stale")
    mode.add_argument("--write", action="store_true", help="rewrite the block")
    args = parser.parse_args(argv)
    claude_md = args.claude_md.expanduser()
    try:
        block = render_block(claude_md.parent)
        if not (args.check or args.write):
            print(block)
            return 0
        text = claude_md.read_text(encoding="utf-8")
        new = splice(text, block)
    except (RosterTableError, OSError, UnicodeDecodeError) as exc:
        print(exc, file=sys.stderr)
        return 2
    if args.check:
        print(("current: " if new == text else "stale: ") + str(claude_md))
        return 0 if new == text else 1
    if new != text:
        claude_md.write_text(new, encoding="utf-8")
    print(f"written: {claude_md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
