# Doctor area `manifests` (agent-manifest): drift from the roster copy,
# broken manifests, missing requirements, standalone-contract breaches.

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from doctor_checks import manifests


@pytest.fixture
def world(tmp_path: Path, monkeypatch):
    home = tmp_path / "inst"
    home.mkdir()
    repo = tmp_path / "repos/ledger"
    (repo / "bin").mkdir(parents=True)
    (repo / "bin/send.py").write_text("print('hi')\n")
    monkeypatch.setattr(manifests.shutil, "which", lambda name: "/bin/" + name)
    return SimpleNamespace(home=home, repo=repo, ctx=SimpleNamespace(home=home))


def write(world, manifest: dict | str, entry: dict) -> None:
    text = (
        manifest
        if isinstance(manifest, str)
        else json.dumps({"schema": 1, "name": "ledger", "role": "finance", **manifest})
    )
    (world.repo / "agent.json").write_text(text)
    roster = {"agents": {"ledger@p": {"home": str(world.repo), **entry}}}
    (world.home / "roster.json").write_text(json.dumps(roster))


def statuses(world) -> list:
    return [(r.status, r.evidence) for r in manifests.check_manifests(world.ctx)]


def test_in_step_is_green(world):
    write(world, {"defaults": {"max_turns": 30},
                  "gated_scripts": {"bin/send.py": ["list"]}},
          {"role": "finance", "max_turns": 30,
           "gated_scripts": {"bin/send.py": ["list"]}})  # fmt: skip
    assert statuses(world) == [("green", "ledger@p: manifest in step")]


def test_drift_is_amber_and_names_the_keys(world):
    write(world, {"defaults": {"max_turns": 99},
                  "gated_scripts": {"bin/send.py": []}},
          {"role": "finance", "max_turns": 30})  # fmt: skip
    ((status, text),) = statuses(world)
    assert status == "amber"
    assert "max_turns" in text and "gated_scripts" in text


def test_broken_manifest_is_red(world):
    write(world, "{nope", {"role": "finance"})
    ((status, text),) = statuses(world)
    assert status == "red" and "falls back to the roster's copy" in text


def test_missing_cli_and_mcp_are_named(world, monkeypatch):
    monkeypatch.setattr(manifests.shutil, "which", lambda name: None)
    write(
        world, {"requires": {"clis": ["soffice"], "mcp": ["mail"]}}, {"role": "finance"}
    )
    text = " ".join(t for _, t in statuses(world))
    assert "soffice" in text and "MCP server mail" in text


def test_mcp_found_in_a_parent_opencode_json(world):
    (world.repo.parent / "opencode.json").write_text(json.dumps({"mcp": {"mail": {}}}))
    write(world, {"requires": {"mcp": ["mail"]}}, {"role": "finance"})
    assert statuses(world) == [("green", "ledger@p: manifest in step")]


def test_engine_reference_names_file_and_line(world):
    (world.repo / "bin/send.py").write_text(
        "x = 1\np = '~/.config/retinue/instance/bin'\n"
    )
    write(world, {}, {"role": "finance"})
    ((status, text),) = statuses(world)
    assert status == "amber" and "bin/send.py:2" in text


def test_owned_data_and_linked_skills_are_not_scanned(world, tmp_path):
    (world.repo / "data").mkdir()
    (world.repo / "data/notes.md").write_text("see roster.json\n")
    other = tmp_path / "other"
    other.mkdir()
    (other / "SKILL.md").write_text("reads instance.json\n")
    (world.repo / "skills").mkdir()
    (world.repo / "skills/linked").symlink_to(other)
    write(world, {"owns": ["data"]}, {"role": "finance"})
    assert statuses(world) == [("green", "ledger@p: manifest in step")]


def test_no_manifest_anywhere_is_one_green_line(world):
    (world.home / "roster.json").write_text(
        json.dumps({"agents": {"x@p": {"home": str(world.repo)}}})
    )
    assert statuses(world) == [("green", "no recruited agent repo has a manifest")]


# --[ private data/ (dissolve-packs D3) ]-------------------------------------


def git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True, capture_output=True,
    )  # fmt: skip


def test_owned_data_missing_is_amber_pointing_at_example(world):
    (world.repo / "example").mkdir()
    write(world, {"owns": ["data"]}, {"role": "finance"})
    ((status, text),) = statuses(world)
    assert status == "amber" and "data/" in text and "missing" in text
    (result,) = manifests.check_manifests(world.ctx)
    assert str(world.repo / "example") in result.fix


def test_data_not_owned_is_not_checked(world):
    write(world, {}, {"role": "finance"})
    assert statuses(world) == [("green", "ledger@p: manifest in step")]


def test_owned_data_ignored_by_git_is_green(world):
    git(world.repo, "init", "-q")
    (world.repo / ".gitignore").write_text("data/\n")
    (world.repo / "data").mkdir()
    (world.repo / "data/accounts.json").write_text("{}\n")
    write(world, {"owns": ["data"]}, {"role": "finance"})
    assert statuses(world) == [("green", "ledger@p: manifest in step")]


def test_owned_data_not_ignored_is_red(world):
    git(world.repo, "init", "-q")
    (world.repo / "data").mkdir()
    (world.repo / "data/accounts.json").write_text("{}\n")
    write(world, {"owns": ["data"]}, {"role": "finance"})
    ((status, text),) = statuses(world)
    assert status == "red" and "does not ignore it" in text


def test_owned_data_tracked_despite_the_ignore_rule_is_red(world):
    git(world.repo, "init", "-q")
    (world.repo / "data").mkdir()
    (world.repo / "data/accounts.json").write_text("{}\n")
    git(world.repo, "add", "data/accounts.json")
    git(world.repo, "commit", "-q", "-m", "oops")
    (world.repo / ".gitignore").write_text("data/\n")
    write(world, {"owns": ["data"]}, {"role": "finance"})
    ((status, text),) = statuses(world)
    assert status == "red" and "tracks files" in text
    (result,) = manifests.check_manifests(world.ctx)
    assert "rm -r --cached data" in result.fix


def test_a_nested_worktree_is_not_scanned_as_part_of_the_repo(tmp_path):
    from doctor_checks import manifests

    repo = tmp_path / "agent"
    (repo / ".wt-x").mkdir(parents=True)
    (repo / "CLAUDE.md").write_text("plain\n")
    (repo / ".wt-x" / ".git").write_text("gitdir: elsewhere\n")
    (repo / ".wt-x" / "CLAUDE.md").write_text("see roster.json\n")
    assert manifests.standalone_breaches(repo) == []
    (repo / "notes.md").write_text("see roster.json\n")
    assert [w for w, _ in manifests.standalone_breaches(repo)] == ["notes.md:1"]
