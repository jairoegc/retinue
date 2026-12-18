# adopt.py (engine-release-install 3.1-3.3, D7): canary, flip `current`,
# record release.json; rollback is the flip back. Real git, fake canaries.

import json
import os
import subprocess
from pathlib import Path

import adopt
import pytest
import release

ENV = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@localhost",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@localhost",
    "HOME": "/nonexistent",
    "PATH": "/usr/bin:/bin",
}


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, env=ENV, check=True, capture_output=True, text=True
    ).stdout.strip()


def tag(repo: Path, version: str) -> None:
    (repo / "VERSION").write_text(version + "\n")
    (repo / "gate").mkdir(exist_ok=True)
    (repo / "gate/common.py").write_text(f"# {version}\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", version)
    git(repo, "tag", "-a", f"v{version}", "-m", "v")


@pytest.fixture
def world(tmp_path):
    gate = tmp_path / "src/retinue-gate"
    gate.mkdir(parents=True)
    git(gate, "init", "-q", "-b", "main")
    for version in ("0.1.0", "0.2.0", "0.3.0"):
        tag(gate, version)
    engine = tmp_path / "engine"
    engine.mkdir()
    (engine / "gate.pin.json").write_text(json.dumps({"version": "0.2.0", "commit": "x"}))  # fmt: skip
    rel = tmp_path / "inst/release.json"
    rel.parent.mkdir()
    seen = []

    def ok(new):
        seen.append(new)
        return True, "fine"

    kw = {
        "release_file": rel,
        "engine_dir": engine,
        "source": gate,
        "opt": tmp_path / "opt",
        "canaries": {"gate": ok},
    }
    return {"rel": rel, "kw": kw, "seen": seen, "opt": tmp_path / "opt", "engine": engine}  # fmt: skip


def current(world, name="gate"):
    return os.readlink(world["opt"] / name / "current")


def test_adopt_installs_runs_the_canary_flips_and_records(world):
    entry = adopt.adopt("gate", "0.2.0", **world["kw"])
    assert world["seen"] == [world["opt"] / "gate/0.2.0"]
    assert current(world) == "0.2.0"  # relative: the opt folder can move
    data = release.read(world["rel"])
    assert data["products"]["gate"] == entry
    assert entry["version"] == "0.2.0" and len(entry["commit"]) == 40
    assert entry["history"] == [] and entry["dev"] is None
    assert data["opt"] == str(world["opt"])


def test_a_failed_canary_changes_nothing(world):
    adopt.adopt("gate", "0.2.0", **world["kw"])
    before = world["rel"].read_text()
    world["engine"].joinpath("gate.pin.json").write_text(json.dumps({"version": "0.3.0", "commit": "x"}))  # fmt: skip
    kw = {**world["kw"], "canaries": {"gate": lambda new: (False, "push ran")}}
    with pytest.raises(adopt.AdoptError, match="canary failed, nothing changed: push ran"):  # fmt: skip
        adopt.adopt("gate", "0.3.0", **kw)
    assert current(world) == "0.2.0" and world["rel"].read_text() == before
    assert (world["opt"] / "gate/0.3.0").exists()  # installed stays, for a retry


def test_a_gate_the_engine_does_not_pin_is_refused(world):
    with pytest.raises(adopt.AdoptError, match="the engine pins gate 0.2.0; this is 0.3.0"):  # fmt: skip
        adopt.adopt("gate", "0.3.0", **world["kw"])
    assert world["seen"] == []
    assert not (world["opt"] / "gate/current").exists()


def test_an_engine_whose_pin_differs_from_the_adopted_gate_is_refused(world, tmp_path):
    adopt.adopt("gate", "0.2.0", **world["kw"])
    new = tmp_path / "eng-new"
    new.mkdir()
    (new / "gate.pin.json").write_text(json.dumps({"version": "0.3.0", "commit": "x"}))  # fmt: skip
    data = release.read(world["rel"])
    with pytest.raises(adopt.AdoptError, match="adopt the gate first"):
        adopt.check_pair("engine", new, data, world["engine"])


def test_previous_flips_back_and_keeps_history_straight(world):
    adopt.adopt("gate", "0.2.0", **world["kw"])
    world["engine"].joinpath("gate.pin.json").write_text(json.dumps({"version": "0.3.0", "commit": "x"}))  # fmt: skip
    adopt.adopt("gate", "0.3.0", **world["kw"])
    assert [h["version"] for h in release.read(world["rel"])["products"]["gate"]["history"]] == ["0.2.0"]  # fmt: skip
    world["engine"].joinpath("gate.pin.json").write_text(json.dumps({"version": "0.2.0", "commit": "x"}))  # fmt: skip
    entry = adopt.previous("gate", **world["kw"])
    assert current(world) == "0.2.0" and entry["version"] == "0.2.0"
    assert [h["version"] for h in entry["history"]] == ["0.3.0"]
    assert release.read(world["rel"])["products"]["gate"] == entry


def test_previous_without_history_is_refused(world):
    adopt.adopt("gate", "0.2.0", **world["kw"])
    with pytest.raises(adopt.AdoptError, match="no earlier gate"):
        adopt.previous("gate", **world["kw"])


def test_dev_points_the_product_at_a_checkout_and_back(world, tmp_path):
    with pytest.raises(adopt.AdoptError, match="adopt a gate version first"):
        adopt.set_dev("gate", tmp_path, release_file=world["rel"])
    adopt.adopt("gate", "0.2.0", **world["kw"])
    adopt.set_dev("gate", tmp_path, release_file=world["rel"])
    data = release.read(world["rel"])
    assert release.product_dir("gate", data) == tmp_path
    adopt.adopt("gate", "0.2.0", **world["kw"])  # re-adopting keeps dev
    assert release.read(world["rel"])["products"]["gate"]["dev"] == str(tmp_path)
    adopt.set_dev("gate", None, release_file=world["rel"])
    data = release.read(world["rel"])
    assert release.product_dir("gate", data) == world["opt"] / "gate/current"


def test_restart_skips_the_server_unless_allowed():
    calls = []

    def run(cmd, **kw):
        calls.append(cmd[-1])
        return subprocess.CompletedProcess(cmd, 0, "", "")

    lines = adopt.restart([adopt.SERVER_UNIT, "retinue-pets-pulse.service"], False, run)  # fmt: skip
    assert calls == ["retinue-pets-pulse.service"]
    assert "ends live sessions" in lines[0] and lines[1].startswith("restarted")
    adopt.restart([adopt.SERVER_UNIT], True, run)
    assert calls[-1] == adopt.SERVER_UNIT


def test_the_cast_canary_parses_every_card(tmp_path):
    folder = tmp_path / "cast/demo"
    folder.mkdir(parents=True)
    (folder / "README.md").write_text("not a card\n")
    assert adopt.canary_cast(tmp_path / "cast") == (False, "no cards")


def test_the_delegation_canary_uses_the_doctor_agent(tmp_path):
    (tmp_path / "roster.json").write_text(json.dumps({"agents": {
        "planner@o": {"role": "planner"}, "doc@o": {"role": "doctor"},
    }}))  # fmt: skip
    assert adopt.doctor_agent(tmp_path) == "doc@o"
    (tmp_path / "roster.json").write_text(json.dumps({"agents": {}}))
    with pytest.raises(adopt.AdoptError, match="role doctor"):
        adopt.doctor_agent(tmp_path)


def test_the_canary_scratch_is_where_the_driver_accepts_it():
    import delegate_canary

    # Not /tmp: a headless run mounts its own empty /tmp.
    assert adopt.CANARY_ROOT == delegate_canary.SCRATCH_ROOT
    assert not str(adopt.CANARY_ROOT).startswith("/tmp")
