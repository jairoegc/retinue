# ----------------------------------------------------------------------------
#  FILE     recruit.py
#  PURPOSE  Recruit a repo as a roster agent: a dev repo as its own
#           senior developer, an agent repo by its `agent.json`.
#  PART OF  retinue
#  CREATED  2026-10-19
# ----------------------------------------------------------------------------
#  WHY      A recruited repo owns its own feature work (devtask.py), inside
#           its company's own rules. This script does only the mechanical
#           part; the orchestrator asks the operator about the org's
#           onboarding and records the answer through --onboarding.
#  READ     Writes into the recruited repo nothing but the gate's hooks in
#           .claude/settings.local.json and that file's exclude line. Never
#           scans the repo for skills: onboarding is asked, not searched.
#  WHY      Freeze at recruit: a manifest's role, defaults and gated scripts
#           are copied into the roster here, where the operator sees them.
#           The agent can edit its own manifest; only a new recruit (the
#           operator's act) carries such an edit into the roster.
# ----------------------------------------------------------------------------
"""Recruit a repo as a roster agent.

With an `agent.json` the entry takes its role, defaults and gated scripts
from it; recruiting again refreshes exactly those keys. Without one the
agent is a `developer`, and recruiting again leaves the entry untouched.

Usage:
    python3 bin/recruit.py <repo-path> [--description TEXT]
        [--onboarding none|<skill>[@<source>]] [--base BRANCH]

The org is the repo's folder under the repo root (<root>/<org>/<repo>).
Prints the agent id and the org's onboarding: "not asked" means the
orchestrator must ask the operator before the first dev task.
"""

import argparse
import copy
import json
import logging
import subprocess
import sys
from pathlib import Path

import agent_manifest
import doctor
import oc_org_config
import onboarding
from instance import FROZEN_KEYS, read_roster_raw
from runtime import GATE_HOOKS, INSTANCE, INSTANCE_HOME, ROSTER_PATH

logger = logging.getLogger("recruit")

LOCAL_SETTINGS = ".claude/settings.local.json"


class RecruitError(Exception):
    """A recruit that must not proceed."""


# --[ 1. target ]-------------------------------------------------------------


def check_target(repo: Path, repo_root: Path) -> str:
    """Return the repo's org, or refuse a path recruiting must not touch."""
    repo, root = repo.resolve(), repo_root.resolve()
    if root not in repo.parents or len(repo.relative_to(root).parts) != 2:
        raise RecruitError(f"{repo} is not <org>/<repo> under the repo root {root}.")
    done = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0 or Path(done.stdout.strip()) != repo:
        raise RecruitError(f"{repo} is not the top of a git repo.")
    return repo.relative_to(root).parts[0]


# --[ 2. roster ]-------------------------------------------------------------


def home_path(repo: Path) -> str:
    # Stored with ~ so the roster survives a different HOME, like the rest.
    try:
        return "~/" + repo.resolve().relative_to(Path.home()).as_posix()
    except ValueError:
        return str(repo.resolve())


def roster_entry(repo: Path, org: str, description: str) -> dict:
    # Delegations to a repo's developer are questions; real work runs in dev
    # task sessions. The limits come from the developer role manifest.
    dev = INSTANCE.catalog["developer"]
    return {
        "role": "developer",
        "description": description,
        "home": home_path(repo),
        "org": org,
        "delegable": True,
        "allowed_tools": list(dev.allowed_tools),
        "max_turns": dev.max_turns,
    }


def frozen_keys(manifest: "agent_manifest.Manifest") -> dict:
    """What a manifest puts into the roster: role, defaults, gated scripts."""
    keys: dict = {"role": manifest.role or manifest.name}
    for key in FROZEN_KEYS:
        if key in manifest.defaults:
            value = manifest.defaults[key]
            keys[key] = list(value) if isinstance(value, list) else value
    if manifest.role_flags:
        keys["role_flags"] = dict(manifest.role_flags)
    if manifest.gated_scripts:
        keys["gated_scripts"] = {
            path: sorted(free) for path, free in sorted(manifest.gated_scripts.items())
        }
    return keys


def check_manifest_role(manifest: "agent_manifest.Manifest") -> None:
    catalog = INSTANCE.catalog
    if manifest.role is not None and manifest.role not in catalog:
        raise RecruitError(
            f"{manifest.path} names role {manifest.role!r}, not in the catalog: "
            f"{', '.join(sorted(catalog))}"
        )
    if (
        manifest.role_md is not None
        and manifest.name in catalog
        and not catalog[manifest.name].source.startswith("agent:")
    ):
        raise RecruitError(
            f"{manifest.path}: name {manifest.name!r} would shadow the catalog "
            "role; rename it or use `role`"
        )


def add_to_roster(
    roster: dict,
    repo: Path,
    org: str,
    description: str,
    manifest: "agent_manifest.Manifest | None" = None,
) -> str:
    """Add the repo's agent to `roster` (in place) and return its id.

    Without a manifest, recruiting again keeps the existing entry untouched:
    it may have been tuned by hand. With one, recruiting again refreshes the
    manifest's keys only (role, defaults, gated scripts); the operator's
    keys stay.
    """
    # An agent already living in this repo keeps its id, whatever the
    # repo's name (an agent `fleet@acme` living in `ops-diagnostics`).
    same_home = [
        agent_id
        for agent_id, entry in roster["agents"].items()
        if entry.get("home")
        and Path(entry["home"]).expanduser().resolve() == repo.resolve()
    ]
    agent_id = same_home[0] if len(same_home) == 1 else f"{repo.resolve().name}@{org}"
    existing = roster["agents"].get(agent_id)
    if existing is not None:
        if Path(existing["home"]).expanduser().resolve() != repo.resolve():
            raise RecruitError(
                f"{agent_id} already names {existing['home']}; rename one repo."
            )
        if manifest is not None:
            fresh = frozen_keys(manifest)
            for key in (*FROZEN_KEYS, "gated_scripts", "role_flags"):
                if key not in fresh:
                    existing.pop(key, None)
            changed = sorted(k for k, v in fresh.items() if existing.get(k) != v)
            existing.update(fresh)
            if changed:
                logger.info(
                    "%s: took %s from its manifest", agent_id, ", ".join(changed)
                )
        return agent_id
    if manifest is None:
        roster["agents"][agent_id] = roster_entry(repo, org, description)
        return agent_id
    roster["agents"][agent_id] = {
        **frozen_keys(manifest),
        "description": description or manifest.description or "",
        "home": home_path(repo),
        "org": org,
        "delegable": True,
        **operator_keys(roster, repo, org, manifest),
    }
    return agent_id


def operator_keys(
    roster: dict, repo: Path, org: str, manifest: "agent_manifest.Manifest"
) -> dict:
    """The keys of a new manifest agent that are the roster's, not the repo's.

    A manifest cannot grant itself scope, so these come from the instance:
    what the repo says it owns becomes its write folders, it reads nothing
    extra, and it runs on the subscription with its org's provider order.
    The operator edits them freely; recruiting again never touches them.
    """
    home = home_path(repo)
    keys: dict = {
        "reads": [],
        "writes": [f"{home}/{item}" for item in manifest.owns],
        "provider": "subscription",
    }
    listed = roster.get("org_providers", {}).get(org)
    if listed:
        keys["providers"] = list(listed)
    return keys


# --[ 3. gate hooks ]---------------------------------------------------------
#
# The hooks come from whatever settings the instance names for the gate, so
# repos recruited after the gate moves get the new hooks with no change here.


def merge_hooks(local: dict, gate_settings: dict) -> dict:
    merged = copy.deepcopy(local)
    hooks = merged.setdefault("hooks", {})
    for event, groups in gate_settings.get("hooks", {}).items():
        local_groups = hooks.setdefault(event, [])
        for group in groups:
            matcher = group.get("matcher")
            target = next(
                (g for g in local_groups if g.get("matcher") == matcher), None
            )
            if target is None:
                local_groups.append(copy.deepcopy(group))
                continue
            present = {h.get("command") for h in target.get("hooks", [])}
            for hook in group.get("hooks", []):
                if hook.get("command") not in present:
                    target.setdefault("hooks", []).append(copy.deepcopy(hook))
    return merged


def ensure_excluded(repo: Path, relative: str) -> None:
    done = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--git-path", "info/exclude"],
        capture_output=True,
        text=True,
        check=True,
    )
    exclude = Path(done.stdout.strip())
    if not exclude.is_absolute():
        exclude = repo / exclude
    lines = exclude.read_text().splitlines() if exclude.exists() else []
    if relative not in lines:
        exclude.parent.mkdir(parents=True, exist_ok=True)
        with exclude.open("a") as out:
            out.write(f"{relative}\n")


def install_gate(repo: Path, gate_settings_path: Path, required=GATE_HOOKS) -> Path:
    """Merge the gate's hooks into the repo's excluded local settings.

    Raises:
        RecruitError: the merged settings would miss a required gate hook.
    """
    target = repo / LOCAL_SETTINGS
    local = json.loads(target.read_text()) if target.exists() else {}
    merged = merge_hooks(local, json.loads(gate_settings_path.read_text()))
    text = json.dumps(merged, indent=2) + "\n"
    missing = [hook for hook in required if hook not in text]
    if missing:
        raise RecruitError(
            f"The gate settings {gate_settings_path} lack {', '.join(missing)}."
        )
    # Exclude first: the file never shows up in `git status`, even briefly.
    ensure_excluded(repo, LOCAL_SETTINGS)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
    return target


# --[ 4. org onboarding ]-----------------------------------------------------
#
# Recorded from the operator's answer, never discovered. A missing key means
# nobody asked yet (bin/onboarding.py).


def onboarding_status(instance_data: dict, org: str):
    try:
        return onboarding.status(instance_data, org)
    except onboarding.OnboardingError as exc:
        raise RecruitError(str(exc)) from exc


def record_onboarding(
    instance_data: dict, org: str, answer: str, base: str | None
) -> None:
    try:
        onboarding.status(instance_data, org)  # refuses the old record
        onboarding.record(instance_data, org, answer, base)
    except onboarding.OnboardingError as exc:
        raise RecruitError(str(exc)) from exc


# --[ 5. command ]------------------------------------------------------------


def recruit(repo: Path, description: str, answer: str | None, base: str | None):
    org = check_target(repo, INSTANCE.repo_root())
    try:
        manifest = agent_manifest.load(repo)
    except agent_manifest.ManifestError as exc:
        raise RecruitError(f"Not recruited: {exc}") from exc
    if manifest is not None:
        check_manifest_role(manifest)
    instance_path = INSTANCE_HOME / "instance.json"
    # Refuse an old record before anything is written.
    onboarding_status(json.loads(instance_path.read_text()), org)
    gate_settings = Path(INSTANCE.service("gate")["settings"])
    install_gate(repo, gate_settings)

    roster = read_roster_raw(ROSTER_PATH)
    agent_id = add_to_roster(roster, repo, org, description, manifest)
    ROSTER_PATH.write_text(json.dumps(roster, indent=2, ensure_ascii=False) + "\n")

    # The repos' Claude skills are invisible to OpenCode while the launcher
    # keeps the Claude compatibility path off; one org-root entry exposes them.
    oc_org_config.ensure(INSTANCE.repo_root() / org)
    oc_org_config.ensure_mirror(INSTANCE.repo_root() / org)

    instance_data = json.loads(instance_path.read_text())
    if answer and manifest is not None:
        # Onboarding is what a dev task runs first in an org's repos; an
        # agent repo has no dev tasks, so the answer would only mark the whole
        # org as asked.
        logger.warning(
            "%s: --onboarding ignored: it applies to developer recruits, not to "
            "agent repos with an agent.json",
            agent_id,
        )
    elif answer:
        record_onboarding(instance_data, org, answer, base)
        instance_path.write_text(
            json.dumps(instance_data, indent=2, ensure_ascii=False) + "\n"
        )
    # The gate knows the new agent only through its policy; a stale one makes
    # every later shell call fail closed, so a failed refresh is an error.
    import gate_policy

    if not gate_policy.refresh(INSTANCE_HOME):
        raise RecruitError(
            f"{agent_id} is recruited but the gate policy is stale; run "
            f"`{gate_policy.regenerate(INSTANCE_HOME)}` in your own terminal."
        )
    if manifest is not None:
        finish_manifest_agent(agent_id)
    return agent_id, org, onboarding_status(instance_data, org)


def finish_manifest_agent(agent_id: str) -> None:
    """Link the agent's skills and say what its cast card still lacks."""
    done = subprocess.run(
        [sys.executable, str(Path(__file__).with_name("link_skills.py")),
         "--agent", agent_id],
        capture_output=True,
        text=True,
        check=False,
    )  # fmt: skip
    if done.returncode != 0:
        logger.warning("skills not linked for %s: %s", agent_id, done.stderr.strip())
    import cast
    import instance

    try:
        loaded = instance.load(INSTANCE_HOME)
        cast.card_for(loaded, agent_id)
    except Exception as exc:  # noqa: BLE001 - advice only, never blocks a recruit
        logger.warning(
            "%s has no cast card (%s); add one to the cast or a `persona` to "
            "its agent.json",
            agent_id,
            exc,
        )


def main(argv: list) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="recruit.py")
    parser.add_argument("repo", type=Path)
    parser.add_argument("--description", default="")
    parser.add_argument("--onboarding")
    parser.add_argument("--lifecycle", help=argparse.SUPPRESS)
    parser.add_argument("--base")
    args = parser.parse_args(argv)
    if args.lifecycle is not None:
        logger.error(
            "--lifecycle was replaced by --onboarding none|<skill>[@<source>]; "
            "old records migrate with `%s`.",
            onboarding.MIGRATE_COMMAND,
        )
        return 1
    try:
        agent_id, org, status = recruit(
            args.repo.expanduser(), args.description, args.onboarding, args.base
        )
    except RecruitError as exc:
        logger.error("%s", exc)
        return 1
    sys.stdout.write(f"agent: {agent_id}\nonboarding of {org}: {json.dumps(status)}\n")
    # Post-check: the new agent's gate must actually resolve.
    return 1 if doctor.post_check(["gate"], agent=agent_id) == doctor.RED_EXIT else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
