# ----------------------------------------------------------------------------
#  FILE     session_context.py
#  PURPOSE  Decide, then assemble, the rules text an OpenCode session gets.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  WHY      OpenCode does not load CLAUDE.md chains by itself, and a session
#           may only run a provider its org lists. One pure function answers
#           both questions.
#  READ     The decision is made BEFORE any file is read: a refused session
#           reads nothing. Files are read in place, never copied.
#  READ     org_providers is both allow-list and order. The OpenCode id the
#           plugin reports is mapped back to its roster id first.
#  GOTCHA   decide() never raises and never returns partial text: any read
#           or flatten failure is a refusal that names the file.
# ----------------------------------------------------------------------------
"""Per-session provider decision plus the flattened rules text."""

from dataclasses import dataclass
from pathlib import Path

import memory_notes
import workflow
from agents_md import InstructionsError, compile_instructions, is_generated_mirror
from provider_policy import (
    PROVIDER_HELP,
    ROSTER_PROVIDER_IDS,
    ROSTER_PROVIDERS,
    SUBSCRIPTION,
    org_providers,
    roster_provider_of,
)

CONTENT_CLASSES = ("public", "internal", "client")
DEFAULT_CONTENT_CLASS = "internal"
# The one provider that sees the operator's own files unless the instance
# says otherwise.
DEFAULT_OPERATOR_PROVIDERS = (SUBSCRIPTION,)
RULES_FILE_NAMES = ("AGENTS.md", "CLAUDE.md")  # first one that exists wins

# --[ 1. org facts ]------------------------------------------------------------
#
# Pure lookups over the loaded instance. Nothing here touches the disk.


def content_class(loaded, org: str | None) -> str:
    """Return what kind of content an org's folders hold.

    Kept for readers of an instance that still declares it; the session
    verdict no longer consults it.

    Raises:
        ValueError: the org declares a class outside public/internal/client.
    """
    declared = (loaded.data["orgs"].get(org) or {}).get("content_class")
    if declared is None:
        return DEFAULT_CONTENT_CLASS
    if declared not in CONTENT_CLASSES:
        raise ValueError(
            f"org {org!r} has content_class {declared!r}; "
            f"expected one of {', '.join(CONTENT_CLASSES)}"
        )
    return declared


def operator_files(loaded, org: str | None) -> list[Path]:
    """Return the operator's own context files for an org, ~ expanded.

    The org's own list wins over the instance-wide one.
    """
    org_record = loaded.data["orgs"].get(org) or {}
    names = org_record.get("operator_context")
    if names is None:
        names = loaded.data.get("operator_context") or []
    return [Path(name).expanduser() for name in names]


def operator_providers(loaded, org: str | None) -> tuple[str, ...]:
    """Return the roster providers that may receive the operator's files.

    The org's own list wins over the instance-wide one; neither present
    means the subscription only.

    Raises:
        ValueError: the list names a provider the roster does not know.
    """
    org_record = loaded.data["orgs"].get(org) or {}
    declared = org_record.get("operator_context_providers")
    if declared is None:
        declared = loaded.data.get("operator_context_providers")
    if declared is None:
        return DEFAULT_OPERATOR_PROVIDERS
    unknown = [name for name in declared if name not in ROSTER_PROVIDERS]
    if unknown:
        raise ValueError(
            "operator_context_providers names unknown providers: "
            f"{', '.join(unknown)}; valid: {', '.join(ROSTER_PROVIDERS)}"
        )
    return tuple(declared)


# --[ 2. decision ]------------------------------------------------------------
#
# Owns allow/refuse. Assumes nothing about files; hands the verdict to the
# assembly section below.


@dataclass(frozen=True)
class Decision:
    """Verdict for one session; text is empty unless allowed."""

    allowed: bool
    reason: str
    text: str
    org: str | None
    provider: str


def _refuse(reason: str, org: str | None, provider: str) -> Decision:
    return Decision(False, reason, "", org, provider)


def _both_ids(opencode_provider_id: str) -> str:
    roster_id = roster_provider_of(opencode_provider_id)
    if roster_id == opencode_provider_id:
        return f"provider {opencode_provider_id!r}"
    return f"provider {opencode_provider_id!r} (roster {roster_id!r})"


def _verdict(loaded, org, opencode_provider_id) -> str | None:
    # Returns the refusal reason, or None when the session may proceed.
    roster_id = ROSTER_PROVIDER_IDS.get(opencode_provider_id)
    if roster_id is None:
        return (
            f"provider {opencode_provider_id!r} has no roster provider id; "
            f"the id table knows {PROVIDER_HELP}"
        )
    allowed = org_providers(loaded.roster, org)
    if allowed is None:
        return f"org {org!r} has no provider list in the roster"
    if roster_id in allowed:
        return None
    where = (
        "the default provider list: no known org for this folder"
        if org is None
        else f"the provider list for org {org!r}"
    )
    return f"{_both_ids(opencode_provider_id)} is not in {where}"


# --[ 3. assembly ]-------------------------------------------------------------
#
# Reads and flattens files in place, only after the decision said yes.


def _display(path: Path) -> str:
    home = Path.home()
    try:
        return f"~/{path.relative_to(home)}"
    except ValueError:
        return str(path)


def _is_stale_mirror(candidate: Path, folder: Path) -> bool:
    # A generated AGENTS.md is a snapshot of the CLAUDE.md beside it, so the
    # source wins. Without that source the mirror is all there is.
    if candidate.name != "AGENTS.md" or not (folder / "CLAUDE.md").exists():
        return False
    return is_generated_mirror(candidate.read_text(encoding="utf-8"))


def _rules_file(folder: Path) -> Path | None:
    for name in RULES_FILE_NAMES:
        candidate = folder / name
        if candidate.exists() and not _is_stale_mirror(candidate, folder):
            return candidate
    return None


def _chain_folders(loaded, org: str, cwd: Path) -> list[Path]:
    # Org folder down to cwd, outer to inner. An agent home outside the repo
    # root has no org folder above it, so only the cwd itself is read.
    top = loaded.repo_root().resolve() / org
    if top != cwd and top not in cwd.parents:
        return [cwd]
    # Walk the finite list of parents, so this cannot loop forever.
    inner_to_outer = []
    for folder in (cwd, *cwd.parents):
        inner_to_outer.append(folder)
        if folder == top:
            break
    return inner_to_outer[::-1]


def _section(header: str, path: Path) -> str:
    return f"{header}\n\n{compile_instructions(path).rstrip()}\n"


def _assemble(loaded, org: str | None, cwd: Path, roster_id: str) -> str:
    # The operator's own files (identity, career, code craft) go to the
    # providers the instance names, and to no other: the subscription only
    # unless it says more.
    sections = (
        [
            _section(f"## Operator context ({_display(path)})", path)
            for path in operator_files(loaded, org)
        ]
        if roster_id in operator_providers(loaded, org)
        else []
    )
    if org is not None:
        for folder in _chain_folders(loaded, org, cwd):
            found = _rules_file(folder)
            if found is not None:
                sections.append(_section(f"## Rules from {_display(found)}", found))
        flow = workflow.rule_block(loaded.data["orgs"].get(org) or {})
        if flow:
            sections.append(flow)
    memory = memory_notes.recall(loaded, cwd)
    if memory:
        sections.append(memory)
    return "\n".join(sections)


# --[ 4. public api ]----------------------------------------------------------


def decide(loaded, cwd: Path, opencode_provider_id: str) -> Decision:
    """Decide whether a session may run and build its context text.

    Args:
        loaded: the loaded instance.
        cwd: the session's folder.
        opencode_provider_id: the OpenCode id of the session's provider.

    Returns:
        A Decision. A refusal carries a reason and no text; this function
        never raises.
    """
    provider = roster_provider_of(opencode_provider_id)
    cwd = Path(cwd).resolve()
    org = loaded.org_of(cwd)
    reason = _verdict(loaded, org, opencode_provider_id)
    if reason is not None:
        return _refuse(reason, org, provider)
    try:
        return Decision(True, "", _assemble(loaded, org, cwd, provider), org, provider)
    except (InstructionsError, OSError, UnicodeDecodeError, ValueError) as exc:
        return _refuse(f"cannot build context: {exc}", org, provider)
