# The shared names live in runtime.py. These tests keep the names swarm.py
# imports from delegate working and keep runtime free of the delegation command.

import subprocess
import sys
from pathlib import Path

import delegate
import instance
import ledger
import pytest
import runtime
import spawn

BIN = Path(__file__).resolve().parent.parent / "bin"

# What swarm.py (an agent repo outside the engine) imports from delegate.
SWARM_IMPORTS = ("INSTANCE", "ROSTER_PATH", "DelegationError")


@pytest.mark.parametrize("name", SWARM_IMPORTS)
def test_delegate_still_serves_what_swarm_imports(name):
    assert getattr(delegate, name) is getattr(runtime, name)
    assert callable(delegate.delegate)


def test_delegate_and_spawn_carry_no_re_export_list():
    assert not hasattr(delegate, "__all__")
    assert not hasattr(spawn, "__all__")


def test_catching_the_old_error_type_catches_a_runtime_error(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    with pytest.raises(delegate.DelegationError):
        runtime.check_provider_env()


# --[ harness ]---------------------------------------------------------------


def test_harness_reads_the_agent_record():
    assert runtime.harness({"harness": "opencode"}) == "opencode"
    assert runtime.harness({"harness": "claude"}) == "claude"


def test_a_record_without_harness_runs_on_opencode():
    assert runtime.harness({}) == "opencode"
    assert runtime.harness(None) == "opencode"


def test_check_harness_refuses_anything_but_opencode():
    runtime.check_harness({})
    runtime.check_harness({"harness": "opencode"})
    for name in ("claude", "copilot"):
        with pytest.raises(runtime.DelegationError, match=name):
            runtime.check_harness({"harness": name})


# --[ the instance's paths ]--------------------------------------------------


def test_sessions_load_from_a_given_path(tmp_path):
    missing = tmp_path / "sessions.json"
    assert runtime.load_sessions(missing) == {}
    missing.write_text('{"a@x": "sid-1"}')
    assert runtime.load_sessions(missing) == {"a@x": "sid-1"}


def test_the_ledger_folder_name_is_ledgers_own():
    assert runtime.LEDGER_PATH.name == ledger.LEDGER_DIR


def test_opencode_bin_is_the_instances_lookup(monkeypatch):
    monkeypatch.setattr(runtime.INSTANCE, "opencode_bin", lambda: Path("/x/opencode"))
    assert runtime.opencode_bin() == Path("/x/opencode")


def test_no_engine_module_resolves_the_opencode_binary_itself():
    for path in BIN.glob("*.py"):
        if path.name == "instance.py":
            continue
        text = path.read_text()
        assert 'shutil.which("opencode")' not in text, path.name


# --[ runtime stands alone ]--------------------------------------------------


def test_runtime_imports_without_the_delegation_or_session_commands():
    code = (
        "import pathlib, sys; sys.path.insert(0, '.'); import instance; "
        f"instance.POINTER = pathlib.Path({str(instance.POINTER)!r}); "
        "import runtime; "
        "assert 'delegate' not in sys.modules, 'delegate'; "
        "assert 'spawn' not in sys.modules, 'spawn'"
    )
    subprocess.run([sys.executable, "-c", code], cwd=BIN, check=True)
