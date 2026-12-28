# ----------------------------------------------------------------------------
#  FILE     test_release_note.py
#  PURPOSE  An approved command gets its logins once: gate writes, box takes.
#  PART OF  retinue
# ----------------------------------------------------------------------------
import sys
from pathlib import Path
from types import SimpleNamespace

import gate_pin
import pytest
import session_shell as shell
import test_session_shell as base
from test_session_shell import SID, record

world = base.world
sys.path.append(str(gate_pin.gate_dir() / "gate"))
import common

pytestmark = pytest.mark.skipif(
    not hasattr(common, "record_release"), reason="the gate in use is before 0.3.6"
)


def release(world, command: str, session: str = SID) -> None:
    folder = shell.state_paths.state_root(shell.instance.current().home)
    common.record_release(
        SimpleNamespace(state_folder=lambda: folder), session, command
    )


def logins_hidden(world, command: str) -> bool:
    argv = shell.command(["-c", command], SID, world / "repos")
    return str(Path.home() / ".ssh") in argv


def test_only_the_released_command_gets_logins_and_only_once(world, monkeypatch):
    monkeypatch.setattr(shell.sandbox, "available", lambda: None)
    home = world / "home"
    (home / ".ssh").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: home)
    record(world, "repos/acme/planning")
    release(world, "git push")

    assert logins_hidden(world, "git push --force")
    assert not logins_hidden(world, "git push")
    assert logins_hidden(world, "git push")


def test_another_sessions_release_is_not_taken(world, monkeypatch):
    record(world, "repos/acme/planning")
    release(world, "git push", session="ses_other")

    assert not shell.take_release(shell.instance.current(), SID, "git push")
