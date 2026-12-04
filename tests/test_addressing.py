import subprocess
import sys
from pathlib import Path

import addressing
import pytest
from addressing import AddressError, Directory

ENGINE = Path(__file__).resolve().parent.parent


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "repo"
    for folder in (
        "agents/orchestrator",
        "agents/docs",
        "acme/planner",
        "acme/acme-context",
        "acme/vision-app",
        "acme/widget-lib/src",
        "acme/.hidden",
        "globex/globex-context",
        "globex/context",
        "loose",
    ):
        (root / folder).mkdir(parents=True)
    roster = {
        "agents": {
            "orchestrator@agents": {
                "home": str(root / "agents/orchestrator"),
                "org": "agents",
            },
            "docs@agents": {"home": str(root / "agents/docs"), "org": "agents"},
            "planner@acme": {"home": str(root / "acme/planner"), "org": "acme"},
            "context@acme": {"home": str(root / "acme/acme-context"), "org": "acme"},
            "context@globex": {
                "home": str(root / "globex/globex-context"),
                "org": "globex",
            },
            "vision-app@acme": {
                "home": str(root / "acme/vision-app"),
                "org": "acme",
            },
        }
    }
    return root, Directory(roster, root, {"agents": {}, "acme": {}, "globex": {}})


def make_worktree(main: Path, worktree: Path) -> None:
    (main / ".git/worktrees" / worktree.name).mkdir(parents=True)
    worktree.mkdir(parents=True)
    (worktree / ".git").write_text(f"gitdir: {main}/.git/worktrees/{worktree.name}\n")


# ---- folders ----


def test_unrecruited_repo_is_implicit(tree):
    root, d = tree
    found = d.folder_agent(root / "acme/widget-lib/src")
    assert found.id == "widget-lib@acme"
    assert found.implicit and found.org == "acme"
    assert found.home == root / "acme/widget-lib"


def test_roster_home_wins(tree):
    root, d = tree
    found = d.folder_agent(root / "acme/acme-context")
    assert (found.id, found.implicit) == ("context@acme", False)


def test_worktree_belongs_to_its_repos_agent(tree):
    root, d = tree
    wt = root / "acme/.wt-vision-app-feat-x"
    make_worktree(root / "acme/vision-app", wt)
    found = d.folder_agent(wt)
    assert found.id == "vision-app@acme"
    assert not found.implicit
    assert found.folder == wt


def test_worktree_of_an_implicit_repo(tree):
    root, d = tree
    wt = root / "acme/widget-lib-fix"
    make_worktree(root / "acme/widget-lib", wt)
    assert d.folder_agent(wt).id == "widget-lib@acme"


def test_orchestrator_folder_is_never_implicit(tree):
    root, d = tree
    found = d.folder_agent(root / "agents/orchestrator")
    assert (found.id, found.implicit) == ("orchestrator@agents", False)


@pytest.mark.parametrize("folder", ["loose", "acme/.hidden", "acme", "."])
def test_folders_outside_every_org_repo_are_nobody(tree, folder):
    root, d = tree
    assert d.folder_agent(root / folder) is None


def test_outside_the_repo_root(tree, tmp_path):
    _, d = tree
    assert d.folder_agent(tmp_path) is None


# ---- names ----


def test_full_id(tree):
    _, d = tree
    assert d.resolve("planner@acme").id == "planner@acme"


def test_implicit_full_id(tree):
    _, d = tree
    assert d.resolve("widget-lib@acme").implicit


def test_short_id_in_callers_org(tree):
    _, d = tree
    found = d.resolve("vision-app", caller_org="acme")
    assert found.id == "vision-app@acme"


def test_short_id_prefers_callers_org(tree):
    _, d = tree
    assert d.resolve("context", caller_org="globex").id == "context@globex"


def test_short_id_by_folder_name(tree):
    _, d = tree
    assert d.resolve("acme-context", caller_org="acme").id == "context@acme"


def test_org_relative_from_anywhere(tree, monkeypatch, tmp_path):
    root, d = tree
    monkeypatch.chdir(tmp_path)
    found = d.resolve("acme/vision-app")
    assert found.folder == root / "acme/vision-app"
    assert found.id == "vision-app@acme"


def test_absolute_path(tree):
    root, d = tree
    assert d.resolve(str(root / "acme/widget-lib")).id == "widget-lib@acme"


def test_ambiguous_short_id_lists_both(tree):
    _, d = tree
    with pytest.raises(AddressError) as err:
        d.resolve("context")
    assert "context@globex" in str(err.value)
    assert "context@acme" in str(err.value)


def test_short_id_limited_to_allowed_orgs(tree):
    _, d = tree
    assert d.resolve("context", allow_orgs=["acme"]).id == "context@acme"


def test_unknown_name_lists_the_forms(tree):
    _, d = tree
    with pytest.raises(AddressError) as err:
        d.resolve("nothing-here")
    assert "<org>/<repo>" in str(err.value) and "<repo>@<org>" in str(err.value)


@pytest.mark.parametrize(
    "name", ["nope@acme", "acme/nope", "/definitely/not/here", "", "x@unknownorg"]
)
def test_refusals(tree, name):
    _, d = tree
    with pytest.raises(AddressError):
        d.resolve(name)


def test_stdlib_only_on_system_python():
    python = "/usr/bin/python3.10"
    if not Path(python).exists():
        python = sys.executable
    done = subprocess.run(
        [
            python,
            "-I",
            "-c",
            "import sys; sys.path.insert(0, sys.argv[1]); import addressing",
            str(ENGINE / "bin"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert addressing.FORMS
