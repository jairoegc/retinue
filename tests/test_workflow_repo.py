"""The work item flow on a scratch repo (git and OpenSpec, no tracker)."""

import json
import shutil
import subprocess
from pathlib import Path

import doctor
import instance
import pytest
import workflow
import workflow_repo
from doctor_checks import flow
from workflow import WorkflowError

ENGINE = Path(__file__).resolve().parent.parent
RECORD = {
    "base_branch": "dev",
    "tracker": {"kind": "linear", "workspace": "x", "teams": ["EX"]},
    "workflow": {
        "stages": {"qa": "QA", "in_progress": "In Progress"},
        "release_branches": ["stage", "prod"],
        "docs": {"kind": "repo"},
    },
}


def git(path: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(path), *args], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


def commit(path: Path, name: str, text: str, message: str) -> None:
    target = path / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
    git(path, "add", "-A")
    git(path, "commit", "-qm", message)


def merge(path: Path, into: str, branch: str) -> None:
    git(path, "switch", "-q", into)
    git(path, "merge", "-q", "--no-ff", branch, "-m", f"merge {branch}")


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "app"
    path.mkdir()
    git(path, "init", "-q", "-b", "prod")
    git(path, "config", "user.email", "t@example.com")
    git(path, "config", "user.name", "t")
    commit(path, "openspec/changes/archive/.gitkeep", "", "init")
    git(path, "branch", "stage")
    git(path, "switch", "-q", "-c", "dev")
    return workflow_repo.Repo(path, RECORD)


def work(repo, branch: str) -> dict:
    return next(w for w in repo.work_branches() if w["branch"] == branch)


def stage(repo, branch: str) -> str:
    return repo.stage(repo.facts(work(repo, branch)))


def deliver(repo, key: str, slug: str) -> str:
    """Start, implement and archive one item on its own branch."""
    names = repo.start("feat", slug, key)
    path, change = repo.path, names["change"]
    commit(path, f"{slug}.txt", "x", f"{key} feat(app): {slug}")
    archived = path / f"openspec/changes/archive/2026-01-01-{change}"
    shutil.move(path / f"openspec/changes/{change}", archived)
    git(path, "add", "-A")
    git(path, "commit", "-qm", f"{key} chore(spec): archive")
    return names["branch"]


def test_start_creates_branch_and_change_together(repo):
    names = repo.start("feat", "retry", "EX-1")

    assert git(repo.path, "rev-parse", "--abbrev-ref", "HEAD") == names["branch"]
    assert (repo.path / "openspec/changes/ex-1-retry/proposal.md").is_file()
    assert stage(repo, names["branch"]) == "in_progress"


def test_start_refuses_a_taken_change_and_leaves_no_branch(repo):
    commit(repo.path, "openspec/changes/ex-1-retry/proposal.md", "p", "add change")

    with pytest.raises(WorkflowError, match="already exists"):
        repo.start("feat", "retry", "EX-1")

    assert repo.ref("feat-EX-1-retry") is None


def test_start_refuses_another_teams_key(repo):
    with pytest.raises(WorkflowError, match="EX"):
        repo.start("feat", "retry", "ZZ-1")
    assert repo.ref("feat-ZZ-1-retry") is None


def test_start_refuses_a_dirty_tree(repo):
    (repo.path / "loose.txt").write_text("x")

    with pytest.raises(WorkflowError, match="uncommitted"):
        repo.start("feat", "retry", "EX-1")


def test_a_spike_has_no_change(repo):
    repo.start("spike", "probe", "EX-2")

    assert repo.ref("spike-EX-2-probe")
    assert not (repo.path / "openspec/changes/ex-2-probe").exists()


def test_open_tasks_keep_it_in_progress_and_not_ready(repo):
    repo.start("feat", "retry", "EX-1")
    commit(repo.path, "openspec/changes/ex-1-retry/tasks.md", "- [ ] a\n", "EX-1 x")

    assert stage(repo, "feat-EX-1-retry") == "in_progress"
    reasons = repo.not_ready(work(repo, "feat-EX-1-retry"))
    assert reasons == [
        "1 open tasks in ex-1-retry",
        "change ex-1-retry is not archived",
    ]


def test_stages_from_qa_to_released(repo):
    branch = deliver(repo, "EX-1", "retry")
    assert stage(repo, branch) == "qa"
    assert repo.not_ready(work(repo, branch)) == []

    merge(repo.path, "dev", branch)
    assert stage(repo, branch) == "ready"

    merge(repo.path, "stage", "dev")
    assert repo.facts(work(repo, branch))["reached"] == ["stage"]
    git(repo.path, "tag", "v1.0.0")
    assert stage(repo, branch) == "ready"

    merge(repo.path, "prod", "stage")
    assert stage(repo, branch) == "released"


def test_a_candidate_tag_does_not_release(repo):
    branch = deliver(repo, "EX-1", "retry")
    merge(repo.path, "dev", branch)
    merge(repo.path, "stage", "dev")
    git(repo.path, "tag", "v1.0.0-rc.1")
    merge(repo.path, "prod", "stage")

    assert stage(repo, branch) == "ready"


def test_a_squash_merge_still_counts_through_the_archived_change(repo):
    branch = deliver(repo, "EX-1", "retry")
    git(repo.path, "switch", "-q", "dev")
    git(repo.path, "merge", "-q", "--squash", branch)
    git(repo.path, "commit", "-qm", "EX-1 feat(app): retry")

    assert stage(repo, branch) == "ready"


def test_release_lists_items_since_the_last_final_tag(repo):
    git(repo.path, "tag", "v0.9.0")
    for number, slug in ((1, "one"), (2, "two")):
        merge(repo.path, "dev", deliver(repo, f"EX-{number}", slug))
    commit(repo.path, "loose.txt", "x", "fix a typo")
    merge(repo.path, "stage", "dev")

    found = repo.release("v1.0.0")

    assert found["previous"] == "v0.9.0"
    assert sorted(found["keys"]) == ["EX-1", "EX-2"]
    assert found["untagged"] == ["fix a typo"]
    assert found["tagged"] is False


def test_cli_status_shows_a_mismatch_and_ready_says_why(repo, monkeypatch, capsys):
    monkeypatch.setattr(workflow, "_open_repo", lambda cwd: repo)
    repo.start("feat", "retry", "EX-1")
    commit(repo.path, "openspec/changes/ex-1-retry/tasks.md", "- [ ] a\n", "EX-1 x")

    assert workflow.main(["status", "--item", "EX-1", "--status", "QA"]) == 0
    assert "MISMATCH" in capsys.readouterr().out
    assert workflow.main(["ready"]) == 1
    assert "not archived" in capsys.readouterr().out
    assert workflow.main(["release", "v1.0.0"]) == 1
    assert "not ready for production" in capsys.readouterr().out


def test_rule_block_is_the_orgs_own_and_bounded():
    block = workflow.rule_block(RECORD)

    assert "qa=QA" in block and "`dev`" in block and "docs/" in block
    assert len(block.encode()) <= workflow.RULE_BLOCK_BYTES
    assert workflow.rule_block({}) == ""


def copy_example(tmp_path: Path, change) -> Path:
    home = tmp_path / "inst"
    shutil.copytree(ENGINE / "instance.example", home)
    data = json.loads((home / "instance.json").read_text())
    change(data)
    (home / "instance.json").write_text(json.dumps(data))
    return home


def test_the_example_instance_shows_a_jira_and_a_linear_flow():
    orgs = instance.load(ENGINE / "instance.example").data["orgs"]

    kinds = {o["tracker"]["kind"] for o in orgs.values() if "workflow" in o}
    assert kinds == {"jira", "linear"}


def test_a_malformed_workflow_fails_loading_and_names_the_field(tmp_path):
    def change(data):
        data["orgs"]["acme"]["workflow"]["stages"]["later"] = "Later"

    with pytest.raises(instance.InstanceError, match=r"orgs\.acme\.workflow.*later"):
        instance.Instance(copy_example(tmp_path, change))


def test_doctor_notes_changes_with_no_item_and_a_missing_guide(tmp_path):
    def change(data):
        data["repo_root"] = str(tmp_path / "repos")
        data["orgs"]["acme"]["workflow"]["guide"] = "guides/flow.md"

    home = copy_example(tmp_path, change)
    agent_home = tmp_path / "repos/acme/planning"
    (agent_home / "openspec/changes/loose-idea").mkdir(parents=True)
    (agent_home / "openspec/changes/abc-1-keyed").mkdir()
    roster = json.loads((home / "roster.json").read_text())
    roster["agents"]["planner@acme"]["home"] = str(agent_home)
    (home / "roster.json").write_text(json.dumps(roster))

    results = flow.check_flow(doctor.make_context(home))

    text = "\n".join(r.evidence for r in results)
    assert "guides/flow.md does not exist" in text
    assert "loose-idea" in text and "abc-1-keyed" not in text


def test_a_worktree_keeps_the_repos_name(repo, tmp_path):
    other = tmp_path / "app-task"
    git(repo.path, "worktree", "add", "-q", "--detach", str(other))

    assert workflow_repo.Repo(other, RECORD).name() == "app"


def test_unpushed_integration_commits_count(repo):
    git(repo.path, "update-ref", "refs/remotes/origin/dev", "dev")
    commit(repo.path, "openspec/changes/loose/proposal.md", "p", "add change")

    assert repo.integration() == ("dev", "refs/heads/dev")
    assert workflow._status(repo, None, None) == ["change loose  no item  no branch"]


def test_a_newer_origin_wins_over_a_stale_local(repo):
    git(repo.path, "switch", "-q", "-c", "other")
    commit(repo.path, "a.txt", "x", "remote work")
    git(repo.path, "update-ref", "refs/remotes/origin/dev", "other")

    assert repo.integration() == ("dev", "refs/remotes/origin/dev")
