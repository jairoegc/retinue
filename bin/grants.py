# ----------------------------------------------------------------------------
#  FILE     grants.py
#  PURPOSE  Decide whether a gated agent may write a path: home or a grant.
#  PART OF  retinue
#  CREATED  2026-10-21
# ----------------------------------------------------------------------------
#  WHY      The roster's `writes` only describes access. Grants are the
#           enforced list, shared by the write-grants hook and by every
#           helper script whose writes the hook can't see.
#  READ     Grants live in <instance>/grants.json and change only through
#           bin/grant.py, behind the operator's approve <id>.
#  GOTCHA   Hooks import this on system python3 (3.10): stdlib only.
#  GOTCHA   Paths compare after resolve(), so `..` and symlinks can't escape,
#           and on exact case: on NTFS under /mnt/c `purchases` and `Purchases`
#           are one folder but compare different. That fails closed.
# ----------------------------------------------------------------------------

import json
import os
from pathlib import Path

import product

GRANTS_FILE = "grants.json"
# Set by delegate.py for routine runs; hooks and scripts inherit it from the
# claude process, and the model can't change it.
ROUTINE_ENV = product.env("ROUTINE")


class GrantError(Exception):
    """Grants can't be read, or a write is outside the agent's grants."""


def load_grants(instance_home: Path) -> list:
    path = Path(instance_home) / GRANTS_FILE
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text())["grants"]
    except (OSError, ValueError, KeyError) as exc:
        raise GrantError(f"Cannot read {path}: {exc}") from exc


def save_grants(instance_home: Path, records: list) -> None:
    text = json.dumps({"grants": records}, indent=2, ensure_ascii=False)
    (Path(instance_home) / GRANTS_FILE).write_text(text + "\n")
    # The gate reads grants from its policy: rewrite it now, or the next
    # write meets a stale policy and is denied.
    import gate_policy

    gate_policy.refresh(Path(instance_home))


def canonical(path: Path) -> Path:
    return Path(path).expanduser().resolve()


def agent_for_dir(project_dir: Path, roster: dict) -> str | None:
    project_dir = canonical(project_dir)
    for agent_id, agent in roster["agents"].items():
        home = canonical(Path(agent["home"]))
        if project_dir == home or home in project_dir.parents:
            return agent_id
    return None


def covers(root: Path, target: Path) -> bool:
    # is_relative_to on resolved paths: `Purchases-old` is not under `Purchases`.
    return target == root or target.is_relative_to(root)


def write_denial(
    agent_id: str,
    target: Path,
    routine: str | None,
    roster: dict,
    records: list,
    orchestrator_id: str,
) -> str | None:
    """Why `agent_id` may not write `target`, or None when it may."""
    if agent_id == orchestrator_id:
        return None
    resolved = canonical(target)
    home = canonical(Path(roster["agents"][agent_id]["home"]))
    if covers(home, resolved):
        return None
    for record in records:
        if record["agent"] != agent_id:
            continue
        if record.get("routine") and record["routine"] != routine:
            continue
        if covers(canonical(Path(record["path"])), resolved):
            return None
    return f"{resolved} is outside {agent_id}'s home and no grant covers it."


def check_write(path: Path) -> None:
    """Refuse a write the calling agent's grants don't cover.

    For helper scripts run inside an agent session: the agent comes from
    CLAUDE_PROJECT_DIR (or the cwd), the routine from RETINUE_ROUTINE. With
    no instance pointer, or outside any agent's home, nothing is enforced,
    the same as the hook.

    Raises:
        GrantError: the write is not covered, or grants can't be read.
    """
    import instance

    try:
        home = instance.resolve_pointer(instance.POINTER)
    except instance.InstanceError:
        return
    loaded = instance.load(home)
    project_dir = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    agent_id = agent_for_dir(project_dir, loaded.roster)
    if agent_id is None:
        return
    reason = write_denial(
        agent_id,
        Path(path),
        os.environ.get(ROUTINE_ENV),
        loaded.roster,
        load_grants(loaded.home),
        loaded.orchestrator["id"],
    )
    if reason:
        raise GrantError(reason)
