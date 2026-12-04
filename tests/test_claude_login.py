# ----------------------------------------------------------------------------
#  FILE     test_claude_login.py
#  PURPOSE  Prove bin/claude_login.py picks the right login and execs claude.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  READ     main() is exercised as a real subprocess so os.execv really runs.
#           HOME is a tmp dir: the pointer and CLAUDE_BIN both derive from it.
# ----------------------------------------------------------------------------
"""Tests for bin/claude_login.py."""

import functools
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "bin"))

from claude_login import login_dir_for
from instance import DEFAULT_CLAUDE_DIR, Instance

WRAPPER = ENGINE / "bin" / "claude_login.py"

# --[ 1. login_dir_for ]-------------------------------------------------------


def _loaded(tmp_path, homes: dict[str, Path], repo_root: Path | None = None):
    # Minimal stand-in: only what Instance.org_of and login_dir_for read.
    agents = {agent_id: {"home": str(home)} for agent_id, home in homes.items()}
    agents["nohome@acme"] = {"role": "x"}

    known_orgs = {"orga", "orgb", "outer", "inner"}

    def dir_for_org(org: str) -> Path:
        # Like Instance.claude_config_dir: unknown org -> default login.
        return tmp_path / "logins" / org if org in known_orgs else DEFAULT_CLAUDE_DIR

    fake = SimpleNamespace(
        roster={"agents": agents},
        claude_config_dir=dir_for_org,
        repo_root=lambda: repo_root if repo_root is not None else tmp_path / "norepo",
    )
    # The real org rule, bound to the stand-in.
    fake.org_of = functools.partial(Instance.org_of, fake)
    return fake


def test_cwd_inside_an_agent_home_gets_that_orgs_login(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    loaded = _loaded(tmp_path, {"x@orga": a, "y@orgb": b})
    assert login_dir_for(loaded, a / "sub") == tmp_path / "logins" / "orga"
    assert login_dir_for(loaded, b) == tmp_path / "logins" / "orgb"


def test_nested_homes_longest_wins(tmp_path):
    outer, inner = tmp_path / "o", tmp_path / "o" / "i"
    inner.mkdir(parents=True)
    loaded = _loaded(tmp_path, {"x@outer": outer, "y@inner": inner})
    assert login_dir_for(loaded, inner / "d") == tmp_path / "logins" / "inner"
    assert login_dir_for(loaded, outer) == tmp_path / "logins" / "outer"


def test_nested_homes_longest_wins_whatever_the_roster_order(tmp_path):
    outer, inner = tmp_path / "o", tmp_path / "o" / "i"
    inner.mkdir(parents=True)
    loaded = _loaded(tmp_path, {"y@inner": inner, "x@outer": outer})
    assert login_dir_for(loaded, inner / "d") == tmp_path / "logins" / "inner"


def test_cwd_outside_every_home_gets_the_default_login(tmp_path):
    home = tmp_path / "a"
    home.mkdir()
    loaded = _loaded(tmp_path, {"x@orga": home})
    assert login_dir_for(loaded, tmp_path / "elsewhere") == DEFAULT_CLAUDE_DIR


def _repo_tree(tmp_path):
    root = tmp_path / "repos"
    (root / "orga" / "plain").mkdir(parents=True)
    (root / "orgb" / "plain" / ".wt-x").mkdir(parents=True)
    (root / "unknown" / "plain").mkdir(parents=True)
    return root


def test_plain_repo_under_an_org_folder_gets_that_orgs_login(tmp_path):
    root = _repo_tree(tmp_path)
    loaded = _loaded(tmp_path, {}, root)
    assert login_dir_for(loaded, root / "orga" / "plain") == tmp_path / "logins/orga"
    assert (
        login_dir_for(loaded, root / "orgb" / "plain" / ".wt-x")
        == tmp_path / "logins/orgb"
    )


def test_plain_repo_under_an_unknown_org_folder_gets_the_default_login(tmp_path):
    root = _repo_tree(tmp_path)
    loaded = _loaded(tmp_path, {}, root)
    assert login_dir_for(loaded, root / "unknown" / "plain") == DEFAULT_CLAUDE_DIR


def test_cwd_outside_the_repo_root_gets_the_default_login(tmp_path):
    root = _repo_tree(tmp_path)
    loaded = _loaded(tmp_path, {}, root)
    assert login_dir_for(loaded, tmp_path / "elsewhere") == DEFAULT_CLAUDE_DIR


def test_the_repo_root_itself_gets_the_default_login(tmp_path):
    root = _repo_tree(tmp_path)
    loaded = _loaded(tmp_path, {}, root)
    assert login_dir_for(loaded, root) == DEFAULT_CLAUDE_DIR


def test_agent_home_is_tried_before_the_path_rule(tmp_path):
    root = _repo_tree(tmp_path)
    loaded = _loaded(tmp_path, {"x@orgb": root / "orga" / "plain"}, root)
    assert login_dir_for(loaded, root / "orga" / "plain") == tmp_path / "logins/orgb"


def test_tilde_home_is_expanded(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    loaded = SimpleNamespace(
        roster={"agents": {"x@orga": {"home": "~/proj"}}},
        claude_config_dir=lambda org: tmp_path / "L",
    )
    loaded.org_of = functools.partial(Instance.org_of, loaded)
    assert login_dir_for(loaded, (tmp_path / "proj").resolve()) == tmp_path / "L"


# --[ 2. main, as a subprocess ]-----------------------------------------------


def _sandbox(tmp_path: Path, *, with_claude=True, with_instance=True) -> dict:
    home = tmp_path / "home"
    (home / ".local/bin").mkdir(parents=True)
    (home / ".config/retinue").mkdir(parents=True)
    record = tmp_path / "record.json"
    if with_claude:
        fake = home / ".local/bin/claude"
        fake.write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, sys\n"
            f"json.dump({{'argv': sys.argv[1:], 'dir': "
            f"os.environ.get('CLAUDE_CONFIG_DIR')}}, open({str(record)!r}, 'w'))\n"
        )
        fake.chmod(0o755)
    org_home = tmp_path / "orgrepo"
    org_home.mkdir()
    if with_instance:
        inst = tmp_path / "inst"
        shutil.copytree(ENGINE / "instance.example", inst)
        data = json.loads((inst / "instance.json").read_text())
        data["orgs"]["acme"] = {"claude_config_dir": str(tmp_path / "acme-login")}
        (inst / "instance.json").write_text(json.dumps(data))
        roster = json.loads((inst / "roster.json").read_text())
        for agent in roster["agents"].values():
            if agent["org"] == "acme":
                agent["home"] = str(org_home)
        (inst / "roster.json").write_text(json.dumps(roster))
        (home / ".config/retinue/instance").symlink_to(inst)
    return {"home": home, "record": record, "org_home": org_home}


def _run(sandbox: dict, cwd: Path, *args: str):
    env = {"HOME": str(sandbox["home"]), "PATH": os.environ["PATH"]}
    return subprocess.run(
        [sys.executable, str(WRAPPER), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_exec_passes_every_argument_through_and_sets_the_org_login(tmp_path):
    box = _sandbox(tmp_path)
    args = ("-p", "--model", "opus", "two words", "--flag=x")
    proc = _run(box, box["org_home"], *args)
    assert proc.returncode == 0, proc.stderr
    seen = json.loads(box["record"].read_text())
    assert seen["argv"] == list(args)
    assert seen["dir"] == str(tmp_path / "acme-login")


def test_cwd_outside_any_agent_runs_on_the_default_login(tmp_path):
    box = _sandbox(tmp_path)
    proc = _run(box, tmp_path, "x")
    assert proc.returncode == 0, proc.stderr
    seen = json.loads(box["record"].read_text())
    assert seen["dir"] == str(box["home"] / ".claude")


def test_missing_real_claude_exits_127_with_a_message(tmp_path):
    box = _sandbox(tmp_path, with_claude=False)
    proc = _run(box, tmp_path, "x")
    assert proc.returncode == 127
    assert "claude" in proc.stderr


def test_broken_instance_falls_back_to_default_with_one_stderr_line(tmp_path):
    box = _sandbox(tmp_path, with_instance=False)
    proc = _run(box, box["org_home"], "x")
    assert proc.returncode == 0, proc.stderr
    seen = json.loads(box["record"].read_text())
    assert seen["dir"] == str(box["home"] / ".claude")
    assert len(proc.stderr.strip().splitlines()) == 1
