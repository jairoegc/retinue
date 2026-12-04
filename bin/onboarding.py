# ----------------------------------------------------------------------------
#  FILE     onboarding.py
#  PURPOSE  An org's onboarding record: read, parse, describe, migrate.
#  PART OF  retinue
#  CREATED  2026-11-21
# ----------------------------------------------------------------------------
#  WHY      The operator is asked once per org whether a company onboarding
#           skill exists, and the answer is recorded under the org as
#           `onboarding`: "none" or {skill, source?}. The engine names the
#           skill and passes the source on verbatim; it never says what the
#           source is.
#  GOTCHA   The old record `lifecycle: {context_repo, onboarding}` is refused
#           where it is read, naming the migration. The instance loader does
#           not refuse it: the gate loads the instance too, and must keep
#           working until the operator migrates.
#  GOTCHA   Runs on system python3 (3.10): stdlib only.
# ----------------------------------------------------------------------------
"""An org's onboarding record (`orgs.<org>.onboarding`)."""

from __future__ import annotations

NOT_ASKED = "not asked"
NONE = "none"
OLD_KEY = "lifecycle"
MIGRATE_COMMAND = "python3 bin/migrate_onboarding.py --apply"


class OnboardingError(Exception):
    """An onboarding answer or record the engine can't use."""


def status(instance_data: dict, org: str):
    """The org's recorded onboarding, or "not asked".

    Raises:
        OnboardingError: the org still has the old `lifecycle` record.
    """
    entry = instance_data.get("orgs", {}).get(org, {}) or {}
    if OLD_KEY in entry:
        raise OnboardingError(
            f"orgs.{org}.{OLD_KEY} is the old record; run `{MIGRATE_COMMAND}` "
            "to rewrite it as onboarding."
        )
    value = entry.get("onboarding", NOT_ASKED)
    if value in (NOT_ASKED, NONE):
        return value
    if not (isinstance(value, dict) and isinstance(value.get("skill"), str)
            and value["skill"]):  # fmt: skip
        raise OnboardingError(
            f'orgs.{org}.onboarding must be "none" or {{"skill": ..., "source": ...}}'
        )
    return value


def parse(answer: str):
    """`none` or `<skill>[@<source>]` as the record to store.

    Raises:
        OnboardingError: an empty skill or source.
    """
    if answer == NONE:
        return NONE
    skill, sep, source = answer.partition("@")
    if not skill or (sep and not source):
        raise OnboardingError(
            f"Onboarding {answer!r} is not 'none' or '<skill>[@<source>]'."
        )
    return {"skill": skill, "source": source} if sep else {"skill": skill}


def record(instance_data: dict, org: str, answer: str, base: str | None) -> None:
    """Store the operator's answer (and base branch) under the org."""
    value = parse(answer)
    org_data = instance_data.setdefault("orgs", {}).setdefault(org, {})
    org_data["onboarding"] = value
    if base:
        org_data["base_branch"] = base


def prompt_line(value) -> str:
    """The dev-task prompt's sentence about the org's onboarding."""
    if isinstance(value, dict):
        line = f"Your org's onboarding is the `{value['skill']}` skill"
        if value.get("source"):
            line += f" (source: {value['source']})"
        return line + "; work by what it set up."
    return "Your org declares no onboarding beyond this repo's own rules."


# --[ migration ]--------------------------------------------------------------


def migrate(instance_data: dict, reverse: bool = False) -> list:
    """Rewrite old records in place; return one line per org changed."""
    changed = []
    for org, entry in (instance_data.get("orgs") or {}).items():
        if not isinstance(entry, dict):
            continue
        if not reverse and OLD_KEY in entry:
            old = entry.pop(OLD_KEY)
            if isinstance(old, dict):
                new = {"skill": old.get("onboarding", "")}
                if old.get("context_repo"):
                    new["source"] = old["context_repo"]
            else:
                new = NONE
            entry["onboarding"] = new
            changed.append(f"{org}: {OLD_KEY} {old!r} -> onboarding {new!r}")
        elif reverse and "onboarding" in entry and OLD_KEY not in entry:
            new = entry.pop("onboarding")
            if isinstance(new, dict):
                old = {"context_repo": new.get("source", ""),
                       "onboarding": new.get("skill", "")}  # fmt: skip
            else:
                old = NONE
            entry[OLD_KEY] = old
            changed.append(f"{org}: onboarding {new!r} -> {OLD_KEY} {old!r}")
    return changed
