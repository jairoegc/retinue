import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "bin"))

import os

# The engine carries no gate (engine-release-install 4.4): the suite runs
# against a real one. A gate set by the caller wins; else the one the
# operator's release.json adopts, else the checkout beside the engine.
# Fixed before any module computes its plugin dir.
if not os.environ.get("RETINUE_GATE_DIR"):
    import gate_pin

    os.environ["RETINUE_GATE_DIR"] = str(gate_pin.gate_dir())

import instance

# Runs before any test module imports an engine module, so every module's
# instance-derived constants come from the neutral example, never from the
# operator's real instance. test_golden and test_no_leak read the real one
# on purpose, through instance.DEFAULT_POINTER.
instance.POINTER = ENGINE / "instance.example"

import subprocess
import tempfile as _tempfile

import state_paths

# Runtime state paths resolve at import against a migration marker in the
# engine's state folder. The suite never sees this machine's marker: an
# empty folder stands in, so every module resolves the instance's old
# folder unless a test points default_state() elsewhere itself.
_SUITE_STATE = Path(_tempfile.mkdtemp(prefix="retinue-suite-state-"))
state_paths.default_state = lambda: _SUITE_STATE


import front_end
import pytest

_T3_CALL = front_end.T3Code._call


def _no_live_front_end(self, args, stdin="", timeout=10):
    if self.run is subprocess.run:
        raise AssertionError(
            f"a test reached the real front-end CLI: {args[:2]}; pass a fake `run`"
        )
    return _T3_CALL(self, args, stdin, timeout)


@pytest.fixture(autouse=True)
def _no_real_gate_policy(monkeypatch, tmp_path):
    # grant.py and recruit.py refresh the gate policy as they write; no test
    # may rewrite the operator's real one, which every live session reads.
    monkeypatch.setenv("RETINUE_GATE_POLICY", str(tmp_path / "gate-policy.json"))


@pytest.fixture(autouse=True)
def _outside_every_org(monkeypatch, tmp_path_factory):
    # The engine checkout belongs to one of the operator's orgs, and a run
    # reads the caller's org from the folder it starts in.
    monkeypatch.chdir(tmp_path_factory.mktemp("cwd"))


@pytest.fixture(autouse=True)
def _not_in_a_box(monkeypatch):
    # Run from a boxed session, the loader would relax for hidden repos.
    monkeypatch.delenv("RETINUE_SESSION_BOX", raising=False)


@pytest.fixture(autouse=True)
def _no_real_probe_records(monkeypatch, tmp_path):
    # The OpenCode canary records its result for gate status; no test may
    # write the operator's record. Appended: bin/ wins a name clash.
    gate = os.path.join(os.environ["RETINUE_GATE_DIR"], "gate")
    if gate not in sys.path:
        sys.path.append(gate)
    import probes

    monkeypatch.setattr(probes, "PROBES_FILE", tmp_path / "probes.json")


@pytest.fixture(autouse=True)
def _guard_live_front_end(monkeypatch):
    # A test once opened real brief sessions through the real instance; no
    # test may reach a live front-end. A fake `run` is unaffected.
    monkeypatch.setattr(front_end.T3Code, "_call", _no_live_front_end)


import notify

NOTIFIED: list = []


@pytest.fixture(autouse=True)
def _no_real_notifications(monkeypatch):
    # schedule, brief and the mailbox notify the operator; no test may reach a
    # configured channel. Calls are recorded in `notified` for the tests that
    # assert on them.
    NOTIFIED.clear()

    def fake_notify(level, **pointers):
        NOTIFIED.append({"level": level, **pointers})
        return notify.Outcome(False, "not sent: test")

    def fake_spawn_send(level, popen=None, **pointers):
        NOTIFIED.append({"level": level, **pointers})
        return "started"

    monkeypatch.setattr(notify, "notify", fake_notify)
    monkeypatch.setattr(notify, "spawn_send", fake_spawn_send)


@pytest.fixture
def notified():
    return NOTIFIED


import tempfile

import headless_opencode

_REAL_OPENCODE_RUN = headless_opencode._run
_TEMP_ROOT = Path(tempfile.gettempdir()).resolve()


def _only_fake_opencode(
    spec, model, account, run_config, opencode_bin, *args, **kwargs
):
    # A test once ran the real `opencode run` (a check run whose fixture
    # assumed the Claude harness) and spent real model calls. Only a fake
    # binary under the temp dir may start.
    if not Path(opencode_bin).resolve().is_relative_to(_TEMP_ROOT):
        raise AssertionError(
            f"a test reached the real opencode binary: {opencode_bin}; "
            "stub run_opencode or point it at a fake under tmp_path"
        )
    return _REAL_OPENCODE_RUN(
        spec, model, account, run_config, opencode_bin, *args, **kwargs
    )


@pytest.fixture(autouse=True)
def _guard_live_opencode_run(monkeypatch):
    monkeypatch.setattr(headless_opencode, "_run", _only_fake_opencode)


import front_end


@pytest.fixture(autouse=True)
def _front_end_state_in_tmp(tmp_path, monkeypatch):
    # The mailbox reads the session -> thread map on every pending call; no
    # test may read or write the operator's.
    d = tmp_path / "front-end-state"
    monkeypatch.setattr(front_end, "STATE_DIR", d)
    monkeypatch.setattr(front_end, "THREADS_FILE", d / "threads.json")


import annotate
import spawn


@pytest.fixture(autouse=True)
def _annotations_in_tmp(tmp_path, monkeypatch):
    # The doctor, delegate and the spend tick refresh the pets annotations;
    # no test may write the operator's file, which the live pulse reads.
    monkeypatch.setattr(annotate, "DEFAULT_PATH", tmp_path / "annotations.json")


@pytest.fixture(autouse=True)
def _spawned_registry_in_tmp(tmp_path, monkeypatch):
    # Every open now writes a registry line; no test may write the
    # instance's. A test that patches SPAWNED_PATH itself still wins.
    monkeypatch.setattr(spawn, "SPAWNED_PATH", tmp_path / "spawned-guard.json")


@pytest.fixture(autouse=True)
def _notify_secrets_in_tmp(tmp_path, monkeypatch):
    # The notifier and the doctor's notify area stat the secrets file; no
    # test may touch the operator's real one.
    monkeypatch.setenv(
        "RETINUE_NOTIFY_SECRETS", str(tmp_path / "notify-secrets" / "notify.conf")
    )


@pytest.fixture
def engine_skill(tmp_path_factory, monkeypatch):
    """An engine with one skill, `demo`: the real engine ships none."""
    import instance

    engine = tmp_path_factory.mktemp("engine")
    (engine / "skills/demo").mkdir(parents=True)
    (engine / "skills/demo/SKILL.md").write_text("x\n")
    monkeypatch.setattr(instance, "engine_dir", lambda home=None: engine)
    return engine
