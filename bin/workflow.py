# ----------------------------------------------------------------------------
#  FILE     workflow.py
#  PURPOSE  One key names the branch, the OpenSpec change and the commits;
#           releases and stages are worked out from facts the caller gives.
#  PART OF  retinue
# ----------------------------------------------------------------------------
#  WHY      A piece of work leaves traces in four places (tracker item, git
#           branch, OpenSpec change, docs). One key ties them together, and
#           the stage of an item is read from git, not typed by hand.
#  READ     The functions above the command line are pure; workflow_repo.py
#           reads git and OpenSpec. The tracker's status is compared only
#           when the caller passes it.
#  GOTCHA   The key is never invented: the engine checks its shape and team
#           prefix and refuses the rest. Uppercase in the branch (Jira links
#           only that form), lowercase in the change (OpenSpec refuses
#           uppercase names).
# ----------------------------------------------------------------------------
"""Names, stages and release facts for work items.

Usage, inside a repo:
    python3 bin/workflow.py start <type> <slug> [--item KEY]
    python3 bin/workflow.py status [--item KEY --status NAME]
    python3 bin/workflow.py ready [--branch NAME]
    python3 bin/workflow.py release <version> [--artifact-present]
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

KEY_RE = re.compile(r"^[A-Z][A-Z0-9]{1,9}-[1-9][0-9]*$")
SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
FINAL_TAG_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
TAG_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)(-rc\.\d+)?$")
TYPES = ("feat", "fix", "chore", "docs", "refactor", "spike")

# Stages in the order the work moves through them. "selected" is before any
# branch exists; "freeze" and "refactor" are set by people, so git cannot show
# them and they are only compared when the caller gives the tracker status.
STAGES = ("selected", "in_progress", "freeze", "qa", "refactor", "ready", "released")
DOCS_KINDS = ("confluence", "repo")
ARTIFACTS = ("package", "binary")
WORKFLOW_KEYS = ("stages", "release_branches", "artifacts", "docs", "guide")
RULE_BLOCK_BYTES = 1024


class WorkflowError(ValueError):
    """A key, name or setting that the flow refuses."""


def check_key(key, teams=None):
    """Return the key, or raise. `teams` is the org's tracker team prefixes."""
    if not isinstance(key, str) or not KEY_RE.match(key):
        raise WorkflowError(f"not a work item key: {key!r} (expected like ABC-123)")
    prefix = key.split("-", 1)[0]
    if teams is not None and prefix not in teams:
        raise WorkflowError(
            f"{key}: prefix {prefix} is not a team of this org "
            f"(valid: {', '.join(sorted(teams)) or 'none'})"
        )
    return key


def check_slug(slug):
    if not isinstance(slug, str) or not SLUG_RE.match(slug):
        raise WorkflowError(f"slug must be lowercase words joined by '-': {slug!r}")
    return slug


def check_type(kind):
    if kind not in TYPES:
        raise WorkflowError(f"type must be one of {', '.join(TYPES)}: {kind!r}")
    return kind


def branch_name(kind, slug, key=None):
    """`feat-ABC-123-retry-sync`, or `feat-retry-sync` without a key."""
    check_type(kind)
    check_slug(slug)
    if key is None:
        return f"{kind}-{slug}"
    return f"{kind}-{check_key(key)}-{slug}"


def change_name(slug, key=None):
    """`abc-123-retry-sync` (lowercase, OpenSpec refuses uppercase), or None
    for a spike, which has no change."""
    check_slug(slug)
    if key is None:
        return slug
    return f"{check_key(key).lower()}-{slug}"


def commit_subject(kind, message, scope, key=None):
    """`ABC-123 feat(sync): message`; the key is omitted when there is none."""
    check_type(kind)
    if not message or not scope:
        raise WorkflowError("a commit needs a scope and a message")
    head = f"{kind}({scope}): {message}"
    return head if key is None else f"{check_key(key)} {head}"


def plan_names(kind, slug, key=None):
    """The names one piece of work uses. A spike gets a branch and no change."""
    return {
        "branch": branch_name(kind, slug, key),
        "change": None if kind == "spike" else change_name(slug, key),
    }


def validate_workflow(workflow):
    """Return a list of problems with an org's `workflow` settings (empty when
    fine). Missing `workflow` is fine: the org works as before."""
    if workflow is None:
        return []
    if not isinstance(workflow, dict):
        return ["workflow must be an object"]
    problems = []
    stages = workflow.get("stages", {})
    if not isinstance(stages, dict):
        problems.append("workflow.stages must be an object")
    else:
        for name, value in stages.items():
            if name not in STAGES:
                problems.append(f"workflow.stages: unknown stage {name!r}")
            elif not isinstance(value, str) or not value.strip():
                problems.append(
                    f"workflow.stages.{name}: needs the tracker status name"
                )
    branches = workflow.get("release_branches", [])
    if not isinstance(branches, list) or not all(
        isinstance(b, str) and b.strip() for b in branches
    ):
        problems.append("workflow.release_branches must be a list of branch names")
    docs = workflow.get("docs")
    if docs is not None:
        if not isinstance(docs, dict) or docs.get("kind") not in DOCS_KINDS:
            problems.append(
                f"workflow.docs.kind must be one of {', '.join(DOCS_KINDS)}"
            )
        elif docs["kind"] == "confluence" and not docs.get("location"):
            problems.append("workflow.docs.location: a Confluence space key is needed")
    artifacts = workflow.get("artifacts", {})
    if not isinstance(artifacts, dict) or not all(
        v in ARTIFACTS for v in artifacts.values()
    ):
        problems.append(
            f"workflow.artifacts must map a repo to {' or '.join(ARTIFACTS)}"
        )
    guide = workflow.get("guide")
    if guide is not None and (not isinstance(guide, str) or not guide.strip()):
        problems.append("workflow.guide must be a path")
    unknown = set(workflow) - set(WORKFLOW_KEYS)
    if unknown:
        problems.append(f"workflow: unknown keys {', '.join(sorted(unknown))}")
    return problems


def parse_release_commits(subjects, teams=None):
    """From commit subjects (newest first), the keys they carry and the
    subjects that carry none, in order and without repeats."""
    keys, untagged = [], []
    for subject in subjects:
        head = subject.split(" ", 1)[0] if subject else ""
        if KEY_RE.match(head):
            if head not in keys and (teams is None or head.split("-", 1)[0] in teams):
                keys.append(head)
        elif subject:
            untagged.append(subject)
    return keys, untagged


def next_version_ok(version, last_final):
    """A final version must be semver and higher than the last final tag."""
    m = FINAL_TAG_RE.match(version or "")
    if not m:
        raise WorkflowError(f"version must look like v1.4.0: {version!r}")
    if last_final is None:
        return version
    lm = FINAL_TAG_RE.match(last_final)
    if not lm:
        raise WorkflowError(f"last final tag is not semver: {last_final!r}")
    if tuple(map(int, m.groups())) <= tuple(map(int, lm.groups())):
        raise WorkflowError(f"{version} is not higher than {last_final}")
    return version


def stage_of(facts):
    """Stage from facts git and OpenSpec can show.

    facts: branch (bool), open_tasks (int), archived (bool, change archived on
    the branch), merged_integration (bool), merged_release (bool, last release
    branch), final_tag (bool, a final semver tag contains the work).
    """
    if not facts.get("branch"):
        return "selected"
    if facts.get("merged_release"):
        return "released" if facts.get("final_tag") else "ready"
    if facts.get("merged_integration"):
        return "ready"
    if facts.get("open_tasks", 0) > 0:
        return "in_progress"
    return "qa"


def compare_status(stage, org_stages, tracker_status):
    """Compare the derived stage with the tracker's status name for it.
    Returns None when they agree, or a line naming the mismatch.
    `org_stages` maps stage name to the org's tracker status."""
    if tracker_status is None:
        return None
    expected = (org_stages or {}).get(stage)
    if expected is None:
        return f"no tracker status set for stage {stage!r}"
    if expected.lower() == tracker_status.lower():
        return None
    return f"stage is {stage} (tracker: {expected}), item says {tracker_status}"


def release_problems(facts, artifact_repo=False):
    """What blocks a release from going to production, as a list of reasons.
    facts: final_tag (bool), artifact_present (bool, when the repo declares one)."""
    problems = []
    if not facts.get("final_tag"):
        problems.append("no final semver tag contains this release")
    if artifact_repo and not facts.get("artifact_present"):
        problems.append(
            "the repo declares an artifact and none is recorded for the tag"
        )
    return problems


def rule_block(record, base_branch=None):
    """What a session is told about its org's flow, at most 1 KiB."""
    settings = record.get("workflow")
    if not settings:
        return ""
    base = base_branch or record.get("base_branch") or "dev"
    stages = settings.get("stages", {})
    release = settings.get("release_branches", [])
    docs = settings.get("docs") or {"kind": "repo"}
    where = docs.get("location") or "docs/"
    names = (
        f"Branch `<type>-<KEY>-<slug>` from `{base}`; change `<key>-<slug>`"
        " (lowercase); commit `<KEY> <type>(<scope>): <message>`."
        f" Types: {', '.join(TYPES)}."
    )
    review = (
        f"The review of the PR to `{base}` is the QA; archive the change in that PR"
        " once it passes."
    )
    lines = [
        "## Work item flow",
        "",
        "Read the item before starting; never invent a key.",
        names,
        review,
    ]
    if release:
        lines.append(
            f"Release: {' then '.join(f'PR to `{b}`' for b in release)}; semver tag"
            f" before `{release[-1]}`, merge commit."
        )
    if stages:
        named = ", ".join(f"{s}={stages[s]}" for s in STAGES if s in stages)
        lines.append(f"Statuses: {named}.")
    lines.append(f"Official docs: {docs['kind']}, {where}.")
    if settings.get("guide"):
        lines.append(f"Detail: {settings['guide']}")
    lines.append(
        "Item changes, PRs and pages are external writes: draft, then approval."
    )
    text = "\n".join(lines) + "\n"
    return text.encode()[:RULE_BLOCK_BYTES].decode(errors="ignore")


# --[ command line ]-----------------------------------------------------------


def _open_repo(cwd):
    import instance
    import workflow_repo

    top = subprocess.run(
        ["git", "-C", str(cwd), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=False,
    )
    if top.returncode:
        raise WorkflowError(f"not a git repository: {cwd}")
    path = Path(top.stdout.strip())
    try:
        record = instance.org_record(path)
    except instance.InstanceError as exc:
        raise WorkflowError(str(exc)) from exc
    problems = validate_workflow(record.get("workflow"))
    if problems:
        raise WorkflowError(problems[0])
    return workflow_repo.Repo(path, record)


def change_key(change):
    """The item key a change name starts with, else None."""
    match = re.match(r"^([a-z][a-z0-9]{1,9}-[1-9][0-9]*)-", change)
    return match.group(1).upper() if match else None


def _status(repo, item, status):
    lines = []
    works = repo.work_branches()
    stages = repo.settings.get("stages", {})
    for work in works:
        facts = repo.facts(work)
        stage = repo.stage(facts)
        parts = [work["branch"], work["key"] or "no item", stage]
        if facts["reached"]:
            parts.append(f"reached {', '.join(facts['reached'])}")
        if facts["open_tasks"]:
            parts.append(f"{facts['open_tasks']} open tasks")
        if item and work["key"] == item:
            mismatch = compare_status(stage, stages, status)
            if mismatch:
                parts.append(f"MISMATCH: {mismatch}")
        lines.append("  ".join(parts))
    taken = {w["change"] for w in works}
    _, base = repo.integration()
    lines += [
        f"change {name}  {change_key(name) or 'no item'}  no branch"
        for name in repo.open_changes(base)
        if name not in taken
    ]
    if item and not any(w["key"] == item for w in works):
        lines.append(f"{item}: no branch in this repo")
    return lines or ["no open work"]


def _ready(repo, branch):
    branch = branch or repo.git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    work = next((w for w in repo.work_branches() if w["branch"] == branch), None)
    if work is None:
        raise WorkflowError(f"{branch} is not a work branch")
    reasons = repo.not_ready(work)
    return (1, ["not ready: " + "; ".join(reasons)]) if reasons else (0, ["ready"])


def _release(repo, version, artifact_present):
    found = repo.release(version)
    kind = repo.settings.get("artifacts", {}).get(repo.name())
    problems = release_problems(
        {"final_tag": found["tagged"], "artifact_present": artifact_present},
        artifact_repo=kind is not None,
    )
    lines = [f"since {found['previous'] or 'the first commit'}"]
    lines.append(
        f"PR text: Fixes {', '.join(found['keys'])}" if found["keys"] else "no items"
    )
    lines += [f"no key: {subject}" for subject in found["untagged"]]
    if kind:
        lines.append(f"confirm the {kind} of {version}")
    if problems:
        lines.append("not ready for production: " + "; ".join(problems))
    else:
        lines.append("ready for production")
    return (1 if problems else 0), lines


def main(argv=None):
    parser = argparse.ArgumentParser(prog="workflow.py")
    sub = parser.add_subparsers(dest="action", required=True)
    start = sub.add_parser("start")
    start.add_argument("type", choices=TYPES)
    start.add_argument("slug")
    start.add_argument("--item")
    status = sub.add_parser("status")
    status.add_argument("--item")
    status.add_argument("--status")
    ready = sub.add_parser("ready")
    ready.add_argument("--branch")
    release = sub.add_parser("release")
    release.add_argument("version")
    release.add_argument("--artifact-present", action="store_true")
    args = parser.parse_args(argv)
    try:
        repo = _open_repo(Path.cwd())
        code = 0
        if args.action == "start":
            names = repo.start(args.type, args.slug, args.item)
            lines = [f"branch {names['branch']}"]
            if names["change"]:
                lines.append(f"change openspec/changes/{names['change']}")
        elif args.action == "status":
            lines = _status(repo, args.item, args.status)
        elif args.action == "ready":
            code, lines = _ready(repo, args.branch)
        else:
            code, lines = _release(repo, args.version, args.artifact_present)
    except WorkflowError as exc:
        print(exc, file=sys.stderr)
        return 2
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    # workflow_repo imports `workflow`: give it this module, so one
    # WorkflowError class is raised and caught.
    sys.modules.setdefault("workflow", sys.modules[__name__])
    sys.exit(main())
