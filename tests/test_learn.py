import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import learn

import roles

TODAY = date(2026, 10, 23)


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "agents/gate"
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "dev", str(path)], check=True)
    git(path, "config", "user.email", "t@example.org")
    git(path, "config", "user.name", "t")
    (path / "CLAUDE.md").write_text("# gate\n")
    git(path, "add", ".")
    git(path, "commit", "-q", "-m", "init")
    return path


# --[ commit ]----------------------------------------------------------------


def test_lines_land_on_a_dated_branch_in_a_worktree(repo):
    tree = learn.commit_lines(repo, ["Never trust a shell flag."], TODAY)
    assert tree == repo.parent / ".wt-gate-learn"
    assert git(tree, "branch", "--show-current") == "learn-20261023"
    assert "- Never trust a shell flag." in (tree / "LEARNED.md").read_text()


def test_the_repos_own_checkout_is_untouched(repo):
    learn.commit_lines(repo, ["x"], TODAY)
    assert git(repo, "branch", "--show-current") == "dev"
    assert not (repo / "LEARNED.md").exists()
    assert git(repo, "status", "--porcelain") == ""


def test_a_second_run_appends_to_the_open_branch(repo):
    learn.commit_lines(repo, ["first"], TODAY)
    tree = learn.commit_lines(repo, ["second"], date(2026, 10, 24))
    text = (tree / "LEARNED.md").read_text()
    assert "- first" in text and "- second" in text
    assert git(tree, "branch", "--show-current") == "learn-20261023"
    assert git(repo, "branch", "--list", "learn-*").count("learn-") == 1


def test_each_run_has_its_own_dated_heading(repo):
    learn.commit_lines(repo, ["first"], TODAY)
    tree = learn.commit_lines(repo, ["second"], date(2026, 10, 24))
    text = (tree / "LEARNED.md").read_text()
    assert "## 2026-10-23" in text and "## 2026-10-24" in text


def test_nothing_is_pushed(repo, monkeypatch):
    calls = []
    real = learn.git
    monkeypatch.setattr(
        learn, "git", lambda r, *a, **k: calls.append(a) or real(r, *a, **k)
    )
    learn.commit_lines(repo, ["x"], TODAY)
    assert not [c for c in calls if "push" in c]


# --[ review ]----------------------------------------------------------------


def test_open_branches_list_their_lines_and_age(repo):
    learn.commit_lines(repo, ["alpha", "beta"], TODAY)
    [entry] = learn.list_open([repo])
    assert entry["repo"] == repo and entry["branch"] == "learn-20261023"
    assert entry["lines"] == ["alpha", "beta"]
    assert entry["age_days"] < 1


def test_no_learn_branch_lists_nothing(repo):
    assert learn.list_open([repo]) == []


def test_merge_puts_the_lines_in_dev_and_cleans_up(repo):
    tree = learn.commit_lines(repo, ["keep me"], TODAY)
    learn.merge_branch(repo, "learn-20261023")
    assert "- keep me" in (repo / "LEARNED.md").read_text()
    assert not tree.exists()
    assert git(repo, "branch", "--list", "learn-*") == ""


def test_merge_refuses_when_the_checkout_is_not_on_dev(repo):
    learn.commit_lines(repo, ["x"], TODAY)
    git(repo, "checkout", "-q", "-b", "feat-other")
    with pytest.raises(learn.LearnError, match="feat-other"):
        learn.merge_branch(repo, "learn-20261023")


def test_drop_removes_branch_and_worktree_without_merging(repo):
    tree = learn.commit_lines(repo, ["x"], TODAY)
    learn.drop_branch(repo, "learn-20261023")
    assert not tree.exists()
    assert git(repo, "branch", "--list", "learn-*") == ""
    assert not (repo / "LEARNED.md").exists()


# --[ classify ]--------------------------------------------------------------


def test_only_public_and_internal_lines_are_kept():
    answer = "1: CLASS internal\n2: CLASS client\n3: CLASS public\n4: CLASS secret"
    kept, dropped = learn.classify(["a", "b", "c", "d"], lambda prompt: answer)
    assert kept == ["a", "c"]
    assert dropped == [("b", "client"), ("d", "secret")]


def test_a_line_the_gate_did_not_classify_is_dropped_as_secret():
    kept, dropped = learn.classify(["a", "b"], lambda prompt: "1: CLASS internal")
    assert kept == ["a"] and dropped == [("b", "secret")]


def test_unreachable_gate_writes_nothing():
    def down(prompt):
        raise learn.DelegationError("gate unreachable")

    with pytest.raises(learn.LearnError, match="gate"):
        learn.classify(["a"], down)


def test_the_prompt_numbers_every_lesson():
    seen = []
    learn.classify(["one", "two"], lambda prompt: seen.append(prompt) or "")
    assert "1. one" in seen[0] and "2. two" in seen[0]


# --[ install ]---------------------------------------------------------------

ROSTER = {
    "agents": {
        "gate@agents": {"role": "gate", "org": "agents", "home": "__GATE__"},
        "app@acme": {"role": "developer", "org": "acme", "home": "__APP__"},
    }
}


ENGINE = Path(__file__).resolve().parent.parent
CATALOG = roles.load_catalog(ENGINE, Path("/nonexistent"))


def roster_for(repo: Path, app: Path) -> dict:
    agents = {
        name: {**agent, "home": str(repo if "GATE" in agent["home"] else app)}
        for name, agent in ROSTER["agents"].items()
    }
    return {"agents": agents}


def test_install_imports_learned_md_once(repo, tmp_path):
    ros = roster_for(repo, tmp_path / "app")
    learn.install(repo, ros, CATALOG)
    learn.install(repo, ros, CATALOG)
    text = (repo / "CLAUDE.md").read_text()
    assert text.count("@LEARNED.md") == 1
    assert (repo / "LEARNED.md").exists()


def test_install_accepts_a_worktree_of_a_roster_repo(repo, tmp_path):
    tree = tmp_path / "agents/.wt-gate-install"
    git(repo, "worktree", "add", "-q", "-b", "feat-install", str(tree), "dev")
    learn.install(tree, roster_for(repo, tmp_path / "app"), CATALOG)
    assert "@LEARNED.md" in (tree / "CLAUDE.md").read_text()
    assert not (repo / "LEARNED.md").exists()


def test_install_refuses_a_developer_repo(repo, tmp_path):
    app = tmp_path / "acme/app"
    app.mkdir(parents=True)
    with pytest.raises(learn.LearnError, match="developer"):
        learn.install(app, roster_for(repo, app), CATALOG)


def test_install_refuses_a_folder_that_is_no_agent(repo, tmp_path):
    other = tmp_path / "random"
    other.mkdir()
    with pytest.raises(learn.LearnError, match="not a roster agent"):
        learn.install(other, roster_for(repo, tmp_path / "app"), CATALOG)


# --[ engine issue drafts ]----------------------------------------------------


def test_a_draft_is_written_with_title_body_and_labels(tmp_path):
    path = learn.write_draft(
        tmp_path, "Role ids miss literal paths", "Body.", ["bug"], TODAY, []
    )
    assert path == tmp_path / "engine-issues/2026-10-23-role-ids-miss-literal-paths.md"
    text = path.read_text()
    assert text.startswith("# Role ids miss literal paths") and "Body." in text
    assert "labels: bug" in text


def test_a_draft_naming_a_deny_listed_word_is_refused(tmp_path):
    with pytest.raises(learn.LearnError, match="acme"):
        learn.write_draft(tmp_path, "t", "the Acme invoice", [], TODAY, ["acme"])
    assert not (tmp_path / "engine-issues").exists()


def test_filing_runs_gh_and_moves_the_draft_with_its_url(tmp_path):
    path = learn.write_draft(tmp_path, "A bug", "Body.", ["bug"], TODAY, [])
    ran = []

    def fake_gh(command):
        ran.append(command)
        return "https://github.com/o/r/issues/7\n"

    filed = learn.file_draft(path, "o/r", fake_gh)
    assert ran[0][:4] == ["gh", "issue", "create", "-R"] and "o/r" in ran[0]
    assert filed == tmp_path / "engine-issues/filed" / path.name
    assert "https://github.com/o/r/issues/7" in filed.read_text()
    assert not path.exists()


def test_a_failed_filing_leaves_the_draft_in_place(tmp_path):
    path = learn.write_draft(tmp_path, "A bug", "Body.", [], TODAY, [])

    def broken(command):
        raise learn.LearnError("gh failed")

    with pytest.raises(learn.LearnError):
        learn.file_draft(path, "o/r", broken)
    assert path.exists()


def test_the_prompt_asks_what_a_line_reveals_not_who_owns_the_repo():
    seen = []
    learn.classify(["x"], lambda prompt: seen.append(prompt) or "")
    assert "what the line itself reveals" in seen[0]
    assert "personal 'agents'" not in seen[0]
