# bin/memory_save.py: a delegated run's answer saved to its org's local store.

import stat
import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "bin"))

import memory_save


def fake_engram(folder: Path) -> Path:
    binary = folder / "opt/engram/3.7.2/engram"
    binary.parent.mkdir(parents=True)
    binary.write_text(
        '#!/bin/sh\necho "$ENGRAM_DATA_DIR|$@" >> "$ENGRAM_DATA_DIR/calls"\n'
    )
    binary.chmod(binary.stat().st_mode | stat.S_IXUSR)
    return binary


def setup(tmp_path, org="acme"):
    state = tmp_path / "state"
    (state / "memory" / org).mkdir(parents=True)
    fake_engram(tmp_path)
    return state, tmp_path / "opt/engram"


def test_saves_into_the_orgs_store(tmp_path):
    state, opt = setup(tmp_path)
    ok = memory_save.save_run(state, opt, "acme", "planner@acme", "task-3", "Did X.")
    assert ok
    calls = (state / "memory/acme/calls").read_text()
    assert str(state / "memory/acme") in calls
    assert "--type discovery" in calls and "planner@acme" in calls and "task-3" in calls


def test_an_org_without_a_store_saves_nothing(tmp_path):
    state, opt = setup(tmp_path)
    assert not memory_save.save_run(state, opt, "globex", "a@globex", None, "Did X.")


def test_no_binary_saves_nothing_and_does_not_raise(tmp_path):
    state, _ = setup(tmp_path)
    assert not memory_save.save_run(
        state, tmp_path / "none", "acme", "a@acme", None, "x"
    )


def test_a_secret_is_never_saved(tmp_path):
    state, opt = setup(tmp_path)
    text = "key " + "sk-" + "a1B2c3D4" * 5
    assert not memory_save.save_run(state, opt, "acme", "a@acme", None, text)
    assert not (state / "memory/acme/calls").exists()


def test_long_text_is_cut(tmp_path):
    state, opt = setup(tmp_path)
    memory_save.save_run(state, opt, "acme", "a@acme", None, "w " * 20000)
    assert len((state / "memory/acme/calls").read_text()) < memory_save.MAX_CHARS + 1000
