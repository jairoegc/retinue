# The builders moved out of the four commands they were written in. Each test
# pins the output on fixed inputs, so a move that changed a name, a path or
# the drop-then-set order fails here rather than in a live run.

import subprocess
import sys
from pathlib import Path

import pytest
import run_env
from headless import RunSpec
from headless_opencode import CLAUDE_LOGIN_WRAPPER

BIN = Path(__file__).resolve().parent.parent / "bin"


# --[ claude ]----------------------------------------------------------------


def spec(**kwargs) -> RunSpec:
    values = {"prompt": "p", "cwd": Path("."), "max_turns": 1, "tools": ()}
    return RunSpec(**{**values, **kwargs})


def test_claude_env_drops_then_sets():
    env = run_env.claude_env({"A": "old", "C": "3"}, env_set={"A": "new", "B": "1"})
    assert env == {"A": "new", "B": "1", "C": "3"}


def test_claude_env_drops_an_inherited_name():
    assert run_env.claude_env({"A": "old", "C": "3"}, env_drop=("A",)) == {"C": "3"}


def test_claude_env_drop_then_set_re_adds_the_name():
    env = run_env.claude_env({"A": "old"}, env_set={"A": "fresh"}, env_drop=("A",))
    assert env == {"A": "fresh"}


def test_claude_env_does_not_mutate_the_base():
    base = {"A": "old"}
    run_env.claude_env(base, env_set={"B": "1"}, env_drop=("A",))
    assert base == {"A": "old"}


# --[ opencode ]--------------------------------------------------------------


def test_opencode_env_keeps_nine_names_and_the_callers_extra(tmp_path):
    account = tmp_path / "acc"
    config_file = account / "config" / "opencode.json"
    env = run_env.opencode_env(
        account,
        config_file,
        {"HOME": "/h", "PATH": "/bin", "SECRET": "s"},
        "GATED",
        {"RETINUE_AGENT": "a@x", "HOME": "/evil"},
    )
    assert env == {
        "RETINUE_AGENT": "a@x",
        "HOME": "/h",
        "XDG_CONFIG_HOME": str(account / "config"),
        "XDG_DATA_HOME": str(account / "data"),
        "XDG_STATE_HOME": str(account / "state"),
        "XDG_CACHE_HOME": str(account / "cache"),
        "OPENCODE_CONFIG": str(config_file),
        "OPENCODE_DISABLE_CLAUDE_CODE": "1",
        "OPENCODE_CLAUDE_PATH": str(CLAUDE_LOGIN_WRAPPER),
        "PATH": "/bin",
        "GATED": "1",
    }


@pytest.mark.parametrize("base", [{}, {"HOME": ""}, {"PATH": "/bin"}])
def test_opencode_env_needs_a_home(tmp_path, base):
    with pytest.raises(ValueError, match="HOME"):
        run_env.opencode_env(tmp_path, tmp_path / "c", base)


def test_opencode_open_env_inherits_only_home_path_and_credentials(monkeypatch):
    monkeypatch.setenv("HOME", "/h")
    monkeypatch.setenv("PATH", "/bin")
    monkeypatch.setenv("OPENCODE_SERVER_USERNAME", "u")
    monkeypatch.setenv("OPENCODE_SERVER_PASSWORD", "p")
    monkeypatch.setenv("OTHER", "x")
    assert run_env.opencode_open_env() == {
        "HOME": "/h",
        "PATH": "/bin",
        "OPENCODE_SERVER_USERNAME": "u",
        "OPENCODE_SERVER_PASSWORD": "p",
    }


# --[ server ]----------------------------------------------------------------


def test_server_env_is_the_opencode_env_plus_the_password(tmp_path):
    account = tmp_path / "acc"
    config_file = account / "config/opencode.json"
    base = {"HOME": "/h", "PATH": "/bin"}
    env = run_env.server_env(account, config_file, "s", base)
    expected = {**run_env.opencode_env(account, config_file, base)}
    expected["OPENCODE_SERVER_PASSWORD"] = "s"
    assert env == expected


def test_server_env_refuses_an_empty_password(tmp_path):
    with pytest.raises(ValueError):
        run_env.server_env(tmp_path, tmp_path / "c", "", {"HOME": "/h"})


# --[ interactive claude ]----------------------------------------------------


def test_interactive_claude_env_drops_the_marker_and_sets_the_login():
    env = run_env.interactive_claude_env(
        Path("/c/corp"), "CONFIG_DIR", "DELEGATED", {"DELEGATED": "1", "A": "x"}
    )
    assert env == {"A": "x", "CONFIG_DIR": "/c/corp"}


# --[ mailbox ]---------------------------------------------------------------


def test_mailbox_env_carries_the_agent_and_the_run():
    assert run_env.mailbox_env("a@x", "r-1", "AGENT", "RUN") == {
        "AGENT": "a@x",
        "RUN": "r-1",
    }


# --[ constants kept equal without an import ]-------------------------------


def test_the_login_wrapper_is_the_one_headless_opencode_uses():
    assert run_env.CLAUDE_LOGIN_WRAPPER == CLAUDE_LOGIN_WRAPPER


def test_run_env_imports_without_the_instance():
    code = (
        "import sys; sys.path.insert(0, '.'); import run_env; "
        "assert 'instance' not in sys.modules; "
        "assert 'delegate' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", code], cwd=BIN, check=True)
