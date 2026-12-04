#!/usr/bin/env python3
# ----------------------------------------------------------------------------
#  FILE     oc_org_config.py
#  PURPOSE  Give an org's repos their OpenCode project config.
#  PART OF  retinue
#  CREATED  2026-11-13
# ----------------------------------------------------------------------------
#  WHY      OpenCode is launched with the Claude compatibility path disabled,
#           so `.claude/skills` is invisible to it. One `skills` entry at the
#           org root fixes every repo below it: a relative path resolves from
#           the working directory, and OpenCode reads configs upwards.
#           The same path off hides the org's CLAUDE.md, so the org root also
#           gets a generated AGENTS.md mirror, which OpenCode reads upwards.
#  READ     Merges, never clobbers: an existing `opencode.json` keeps its MCP
#           and any other keys; only `skills` is ensured. A hand-written
#           AGENTS.md is never replaced.
#  GOTCHA   The org root is not a git repo, so this file is machine state, not
#           something a commit carries. Doctor reports it missing.
# ----------------------------------------------------------------------------
"""Ensure the OpenCode project config at an organization's root."""

import argparse
import json
import logging
import sys
from pathlib import Path

import agents_md

logger = logging.getLogger("oc_org_config")

FILE_NAMES = ("opencode.json", "opencode.jsonc")
SKILLS_ENTRY = ".claude/skills"


def config_path(org_root: Path) -> Path:
    """The config file to use: an existing one of either name, else .json."""
    for name in FILE_NAMES:
        candidate = org_root / name
        if candidate.exists():
            return candidate
    return org_root / "opencode.json"


def ensure(org_root: Path) -> tuple[Path, bool]:
    """Make sure the org config exposes the repos' `.claude/skills`.

    Returns:
        (path, changed). An existing file keeps every other key.
    """
    path = config_path(org_root)
    data: dict = {}
    if path.exists():
        try:
            data = json.loads(path.read_text())
        except ValueError:
            logger.warning("%s is not valid JSON; leaving it alone", path)
            return path, False
        if not isinstance(data, dict):
            return path, False
    skills = data.get("skills")
    if isinstance(skills, list) and SKILLS_ENTRY in skills:
        return path, False
    if not isinstance(skills, list):
        skills = []
    data["skills"] = [*skills, SKILLS_ENTRY]
    data.setdefault("$schema", "https://opencode.ai/config.json")
    path.write_text(json.dumps(data, indent=2) + "\n")
    return path, True


def mirror_state(org_root: Path) -> str:
    """The org's AGENTS.md mirror: "none", "current", "missing", "stale",
    "hand-written" or "broken".

    "none" means the org has no CLAUDE.md, so there is nothing to mirror.
    """
    claude_md, mirror = org_root / "CLAUDE.md", org_root / "AGENTS.md"
    if not claude_md.is_file():
        return "none"
    if not mirror.exists():
        return "missing"
    text = mirror.read_text()
    if not agents_md.is_generated_mirror(text):
        return "hand-written"
    try:
        expected = agents_md.render_mirror(claude_md)
    except agents_md.InstructionsError:
        return "broken"
    return "current" if text == expected else "stale"


def ensure_mirror(org_root: Path) -> tuple[Path, bool]:
    """Write the org's AGENTS.md from its CLAUDE.md when missing or stale.

    OpenCode runs with the Claude compatibility path off read AGENTS.md
    upwards from the working folder but never CLAUDE.md, so without the
    mirror no run below the org sees the org's rules. A hand-written
    AGENTS.md is left alone.

    Returns:
        (path, changed).
    """
    mirror = org_root / "AGENTS.md"
    if mirror_state(org_root) not in ("missing", "stale"):
        return mirror, False
    try:
        mirror.write_text(agents_md.render_mirror(org_root / "CLAUDE.md"))
    except agents_md.InstructionsError as exc:
        logger.warning("%s not written: %s", mirror, exc)
        return mirror, False
    return mirror, True


def has_skills(path: Path) -> bool:
    """True when the file exists and already exposes the repos' skills."""
    if not path.exists():
        return False
    try:
        data = json.loads(path.read_text())
    except ValueError:
        return False
    skills = data.get("skills") if isinstance(data, dict) else None
    return isinstance(skills, list) and SKILLS_ENTRY in skills


def org_roots(roster: dict, repo_root: Path) -> list[Path]:
    """Every org folder that has a roster agent, once each."""
    roots: dict[str, Path] = {}
    for agent in roster.get("agents", {}).values():
        home = Path(str(agent.get("home", ""))).expanduser()
        try:
            relative = home.resolve().relative_to(repo_root.resolve())
        except (ValueError, OSError):
            continue
        if not relative.parts:
            continue
        roots.setdefault(relative.parts[0], repo_root / relative.parts[0])
    return [roots[name] for name in sorted(roots)]


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("org_root", type=Path, nargs="+")
    args = parser.parse_args(argv)
    for root in args.org_root:
        for path, changed in (ensure(root), ensure_mirror(root)):
            sys.stdout.write(f"{path}: {'written' if changed else 'already set'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
