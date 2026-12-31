# The builders moved out of the four commands they were written in. Each test
# pins the output on fixed inputs, so a move that changed a name, a path or
# the drop-then-set order fails here rather than in a live run.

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
