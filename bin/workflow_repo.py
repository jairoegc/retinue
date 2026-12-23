# ----------------------------------------------------------------------------
#  FILE     workflow_repo.py
#  PURPOSE  Read and write one repo for the work item flow (git and OpenSpec).
#  PART OF  retinue
# ----------------------------------------------------------------------------
#  WHY      workflow.py decides from facts; this file collects them, without a
#           model and without calling any tracker.
#  READ     "Has this work reached a ref" is answered first by the archived
#           change being there: the change is archived inside the PR, so it
#           survives a squash merge. Work with no change (spikes, a fix after
#           a failed integration QA) falls back to commit ancestry.
#  GOTCHA   Without a change, a fast-forward merge looks like a new branch:
#           both put the tip on the ref's first-parent line.
# ----------------------------------------------------------------------------
"""Branches, changes, tags and releases of one repo."""

import re
import subprocess
from pathlib import Path

import workflow

CHANGES = "openspec/changes"
ARCHIVE = f"{CHANGES}/archive"
OPEN_TASK_RE = re.compile(r"^\s*- \[ \]", re.MULTILINE)
DEFAULT_INTEGRATION = "dev"
KIND_AND_REST = re.compile(rf"^({'|'.join(workflow.TYPES)})-(.+)$")
KEYED_REST = re.compile(r"^([A-Z][A-Z0-9]{1,9}-[1-9][0-9]*)-(.+)$")


class Repo:
    def __init__(self, path: Path, record: dict | None = None):
        """`record` is the org's entry in instance.json (may be empty)."""
        self.path = Path(path)
        record = record or {}
        self.settings = record.get("workflow") or {}
        self.teams = (record.get("tracker") or {}).get("teams") or None
        self._declared_base = record.get("base_branch")

    # --[ 1. git ]------------------------------------------------------------

    def git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["git", "-C", str(self.path), *args],
            capture_output=True,
            text=True,
            check=check,
        )

    def name(self) -> str:
        """The repo's folder name, also when `path` is one of its worktrees."""
        common = self.git("rev-parse", "--git-common-dir").stdout.strip()
        return (self.path / common).resolve().parent.name

    def ref(self, branch: str) -> str | None:
        """`origin/<branch>` when it exists, else the local branch, else None."""
        for name in (f"refs/remotes/origin/{branch}", f"refs/heads/{branch}"):
            if not self.git(
                "rev-parse", "--verify", "--quiet", name, check=False
            ).returncode:
                return name
        return None

    def integration(self) -> tuple[str, str]:
        """(branch name, ref) work branches start from."""
        name = self._declared_base or DEFAULT_INTEGRATION
        ref = self.ref(name)
        local = f"refs/heads/{name}"
        # Commits not pushed yet are still part of the work so far.
        if (
            ref
            and ref != local
            and self.git("rev-parse", "--verify", "--quiet", local, check=False).stdout
            and self.is_ancestor(ref, local)
        ):
            ref = local
        if ref is None:
            raise workflow.WorkflowError(
                f"no integration branch {name!r}; set base_branch for the org"
            )
        return name, ref

    def release_refs(self) -> list[tuple[str, str]]:
        """The org's release branches this repo has, in order."""
        names = self.settings.get("release_branches", [])
        return [(name, ref) for name in names if (ref := self.ref(name))]

    def is_ancestor(self, tip: str, ref: str) -> bool:
        return not self.git(
            "merge-base", "--is-ancestor", tip, ref, check=False
        ).returncode

    def tree(self, ref: str, folder: str) -> list[str]:
        """Names directly under a folder at a ref."""
        out = self.git("ls-tree", "--name-only", ref, f"{folder}/", check=False)
        return [line.rsplit("/", 1)[-1] for line in out.stdout.splitlines()]

    def show(self, ref: str, path: str) -> str | None:
        out = self.git("show", f"{ref}:{path}", check=False)
        return None if out.returncode else out.stdout

    # --[ 2. changes ]--------------------------------------------------------

    def archived_folder(self, ref: str, change: str) -> str | None:
        pattern = re.compile(rf"^\d{{4}}-\d{{2}}-\d{{2}}-{re.escape(change)}$")
        for name in self.tree(ref, ARCHIVE):
            if pattern.match(name):
                return f"{ARCHIVE}/{name}"
        return None

    def change_at(self, ref: str, change: str) -> dict | None:
        """{archived, open_tasks} of a change at a ref, None when absent."""
        folder = self.archived_folder(ref, change)
        archived = folder is not None
        if folder is None:
            if change not in self.tree(ref, CHANGES):
                return None
            folder = f"{CHANGES}/{change}"
        tasks = self.show(ref, f"{folder}/tasks.md") or ""
        return {"archived": archived, "open_tasks": len(OPEN_TASK_RE.findall(tasks))}

    def open_changes(self, ref: str) -> list[str]:
        return [n for n in self.tree(ref, CHANGES) if n not in ("archive", ".gitkeep")]

    # --[ 3. work branches ]--------------------------------------------------

    def parse_branch(self, name: str) -> dict | None:
        match = KIND_AND_REST.match(name)
        if not match:
            return None
        kind, rest = match.groups()
        keyed = KEYED_REST.match(rest)
        key, slug = keyed.groups() if keyed else (None, rest)
        if not workflow.SLUG_RE.match(slug):
            return None
        change = None if kind == "spike" else workflow.change_name(slug, key)
        return {
            "branch": name,
            "kind": kind,
            "key": key,
            "slug": slug,
            "change": change,
        }

    def work_branches(self) -> list[dict]:
        """Local and origin branches that follow the naming, local first."""
        out = self.git(
            "for-each-ref",
            "--format=%(refname)",
            "refs/heads",
            "refs/remotes/origin",
        )
        found: dict = {}
        for ref in out.stdout.splitlines():
            name = re.sub(r"^refs/(heads|remotes/origin)/", "", ref)
            parsed = self.parse_branch(name)
            if parsed and name not in found:
                found[name] = {**parsed, "ref": ref}
        return list(found.values())

    def landed(self, work: dict, ref: str) -> bool:
        if work["change"] and self.archived_folder(ref, work["change"]):
            return True
        tip = self.git("rev-parse", work["ref"]).stdout.strip()
        if not self.is_ancestor(tip, ref):
            return False
        mainline = self.git("rev-list", "--first-parent", ref).stdout.split()
        return tip not in mainline

    def final_tags(self) -> list[str]:
        """Final semver tags, lowest first."""
        names = self.git("tag", "-l", "v*").stdout.split()
        final = [n for n in names if workflow.FINAL_TAG_RE.match(n)]
        return sorted(
            final,
            key=lambda n: tuple(map(int, workflow.FINAL_TAG_RE.match(n).groups())),
        )

    def facts(self, work: dict) -> dict:
        _, base = self.integration()
        change = self.change_at(work["ref"], work["change"]) if work["change"] else None
        releases = self.release_refs()
        reached = [name for name, ref in releases if self.landed(work, ref)]
        ahead = int(self.git("rev-list", "--count", f"{base}..{work['ref']}").stdout)
        return {
            "branch": True,
            "change": change,
            "open_tasks": change["open_tasks"] if change else 0,
            "archived": change["archived"] if change else None,
            "ahead": ahead,
            "merged_integration": self.landed(work, base),
            "reached": reached,
            "merged_release": bool(releases) and releases[-1][0] in reached,
            "final_tag": any(
                self.landed(work, f"refs/tags/{tag}") for tag in self.final_tags()
            ),
        }

    def stage(self, facts: dict) -> str:
        merged = facts["merged_integration"] or facts["reached"]
        # A branch with nothing committed yet is not waiting for QA.
        if not merged and not facts["ahead"]:
            return "in_progress"
        return workflow.stage_of(facts)

    def not_ready(self, work: dict) -> list[str]:
        """Why the pull request to the integration branch may not merge."""
        facts = self.facts(work)
        reasons = []
        if not facts["ahead"]:
            reasons.append("nothing committed on the branch")
        if facts["open_tasks"]:
            reasons.append(f"{facts['open_tasks']} open tasks in {work['change']}")
        if facts["change"] and not facts["archived"]:
            reasons.append(f"change {work['change']} is not archived")
        return reasons

    # --[ 4. release ]--------------------------------------------------------

    def release(self, version: str) -> dict:
        """Items since the previous final tag, up to `version` when it is
        tagged, else up to the first release branch (or integration)."""
        finals = self.final_tags()
        tagged = version in finals
        if tagged:
            previous = finals[: finals.index(version)]
            last = previous[-1] if previous else None
            top = f"refs/tags/{version}"
        else:
            last = finals[-1] if finals else None
            workflow.next_version_ok(version, last)
            releases = self.release_refs()
            top = releases[0][1] if len(releases) > 1 else self.integration()[1]
        span = f"refs/tags/{last}..{top}" if last else top
        subjects = self.git("log", "--no-merges", "--format=%s", span).stdout
        keys, untagged = workflow.parse_release_commits(
            subjects.splitlines(), self.teams
        )
        return {"previous": last, "keys": keys, "untagged": untagged, "tagged": tagged}

    # --[ 5. start ]----------------------------------------------------------

    def start(self, kind: str, slug: str, key: str | None = None) -> dict:
        """Create the branch from integration and its change, both or neither."""
        if key is not None:
            workflow.check_key(key, self.teams)
        names = workflow.plan_names(kind, slug, key)
        branch, change = names["branch"], names["change"]
        _, base = self.integration()
        if self.git("status", "--porcelain").stdout.strip():
            raise workflow.WorkflowError("the working tree has uncommitted changes")
        if self.ref(branch):
            raise workflow.WorkflowError(f"branch {branch} already exists")
        folder = self.path / CHANGES / change if change else None
        if change:
            if not (self.path / "openspec").is_dir():
                raise workflow.WorkflowError("this repo has no openspec/ folder")
            if folder.exists() or self.change_at(base, change):
                raise workflow.WorkflowError(f"change {change} already exists")
        before = self.git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        self.git("switch", "-q", "--no-track", "-c", branch, base)
        try:
            if folder:
                folder.mkdir(parents=True)
                title = f"{key}: {slug}" if key else slug
                (folder / "proposal.md").write_text(f"# {title}\n\n## Why\n\n")
        except OSError:
            self.git("switch", "-q", before)
            self.git("branch", "-q", "-D", branch)
            raise
        return names
