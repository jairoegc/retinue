# ----------------------------------------------------------------------------
#  FILE     test_session_shell.py
#  PURPOSE  Which session commands are boxed, run as before, or refused.
#  PART OF  retinue
# ----------------------------------------------------------------------------
import json
import shutil
import subprocess
from pathlib import Path

import instance
import pytest
import sandbox
import session_shell as shell

ENGINE = Path(__file__).resolve().parent.parent
needs_bwrap = pytest.mark.skipif(sandbox.available() is not None, reason="no bwrap")
SID = "ses_abc123"


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A synthetic instance with two orgs; `acme` is boxed."""
    tmp_path = tmp_path.resolve()
    home = tmp_path / "inst"
    shutil.copytree(ENGINE / "instance.example", home)
    for folder in ("repos/acme/planning", "repos/personal/app"):
        (tmp_path / folder).mkdir(parents=True)
    (tmp_path / "repos/acme/planning/mine.txt").write_text("MINE")
    (tmp_path / "repos/personal/app/theirs.txt").write_text("THEIRS")
    data = json.loads((home / "instance.json").read_text())
    data["repo_root"] = str(tmp_path / "repos")
    data["services"]["gate"]["session_sandbox"] = ["acme"]
    (home / "instance.json").write_text(json.dumps(data))
    roster = json.loads((home / "roster.json").read_text())
    roster["agents"]["planner@acme"]["home"] = str(tmp_path / "repos/acme/planning")
    roster["agents"]["chief@personal"]["home"] = str(tmp_path / "repos/personal/chief")
    (home / "roster.json").write_text(json.dumps(roster))
    loaded = instance.Instance(home)
    monkeypatch.setattr(instance, "current", lambda: loaded)
    state = tmp_path / "state"
    monkeypatch.setattr(shell.state_paths, "state_root", lambda *_: state)
    monkeypatch.setattr(shell, "TMP_ROOT", tmp_path / "scratch")
    return tmp_path


def record(world: Path, folder: str) -> None:
    path = shell.record_path(instance.current(), SID)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"folder": str(world / folder)}))


def argv(world: Path, script: str, sid: str = SID, cwd: str = "repos") -> list:
    return shell.command(["-c", script], sid, world / cwd)


def test_an_org_not_in_the_list_runs_as_before(world):
    record(world, "repos/personal/app")

    assert argv(world, "true") == ["/bin/bash", "-c", "true"]


def test_the_orchestrators_folder_runs_as_before(world):
    (world / "repos/personal/chief").mkdir()
    record(world, "repos/personal/chief")

    assert argv(world, "true") == ["/bin/bash", "-c", "true"]


@pytest.mark.parametrize("sid", ["", "ses_other", "../x"])
def test_an_unknown_session_is_refused(world, sid):
    record(world, "repos/acme/planning")

    with pytest.raises(shell.Refused):
        argv(world, "true", sid=sid)


def test_no_org_in_the_list_needs_no_record(world):
    instance.current().data["services"]["gate"]["session_sandbox"] = []

    assert argv(world, "true", sid="") == ["/bin/bash", "-c", "true"]


def test_without_bwrap_the_command_does_not_run(world, monkeypatch):
    record(world, "repos/acme/planning")
    monkeypatch.setattr(sandbox, "available", lambda: "bwrap is not on the PATH")

    with pytest.raises(shell.Refused, match="bwrap"):
        argv(world, "true")


def test_main_says_why_and_exits_nonzero(world, monkeypatch, capsys):
    monkeypatch.setenv("OPENCODE_SESSION_ID", "ses_nobody")

    assert shell.main(["-c", "true"]) == shell.REFUSED_EXIT
    assert "unknown session" in capsys.readouterr().err


@needs_bwrap
def test_a_boxed_org_reads_itself_and_not_the_other(world):
    record(world, "repos/acme/planning")
    script = f"cat mine.txt; cat {world}/repos/personal/app/theirs.txt"

    done = subprocess.run(
        argv(world, script, cwd="repos/personal/app"),
        capture_output=True,
        text=True,
        check=False,
    )

    assert "MINE" in done.stdout and "THEIRS" not in done.stdout


def test_an_orgs_record_needs_only_the_two_shared_files(world, monkeypatch):
    home = instance.current().home
    monkeypatch.setattr(instance, "resolve_pointer", lambda _: home)
    shutil.rmtree(home / "roles", ignore_errors=True)

    record_of = instance.org_record(world / "repos/acme/planning")

    assert record_of == json.loads((home / "instance.json").read_text())["orgs"]["acme"]
    assert instance.org_record(world) == {}


def test_a_boxed_command_does_not_inherit_the_servers_login():
    accounts = str(shell.gate_policy.OPENCODE_ACCOUNTS_DIR)
    env = {name: "x" for name in shell.run_env.OPENCODE_SERVER_VARS}
    env |= {"XDG_CONFIG_HOME": f"{accounts}/server/config", "XDG_RUNTIME_DIR": "/r"}
    env |= {"PATH": "/bin", "OPENCODE_CONFIG": "c"}

    env |= {"XDG_SESSION_TYPE": "tty", "WSL_INTEROP": "/run/WSL/1"}

    assert shell.boxed_env(env) == {"XDG_SESSION_TYPE": "tty", "PATH": "/bin"}


@needs_bwrap
def test_tmp_is_the_sessions_own_and_persists(world):
    record(world, "repos/acme/planning")
    for script in ("echo kept > /tmp/note", "cat /tmp/note"):
        done = subprocess.run(
            argv(world, script), capture_output=True, text=True, check=False
        )

    assert done.stdout == "kept\n"
    assert (world / "scratch" / SID / "note").read_text() == "kept\n"
