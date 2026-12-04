# bin/gate_policy.py: the policy written from an instance, and refreshed in
# the same process right after the edits that change it.

import json
import shutil
import sys
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "bin"))

import gate_policy
import grants

EXAMPLE = ENGINE / "instance.example"


@pytest.fixture
def home(tmp_path, monkeypatch) -> Path:
    target = tmp_path / "inst"
    shutil.copytree(EXAMPLE, target)
    monkeypatch.setenv(gate_policy.policy.POLICY_ENV, str(tmp_path / "gate.json"))
    return target


def written(tmp_path: Path) -> dict:
    return json.loads((tmp_path / "gate.json").read_text())


def test_the_example_instance_generates_a_valid_policy(home):
    data = gate_policy.generate(home)
    assert data["orchestrator"] in data["agents"]
    assert set(data["scripts"]) == set(gate_policy.GATED_SCRIPTS)
    assert str(home / "roster.json") in data["sources"]


def test_refresh_sees_a_roster_edit_made_in_the_same_process(home, tmp_path):
    assert gate_policy.refresh(home)
    roster_path = home / "roster.json"
    roster = json.loads(roster_path.read_text())
    some = next(iter(roster["agents"]))
    roster["agents"]["extra@" + some.split("@")[1]] = {
        **roster["agents"][some],
        "role": roster["agents"][some]["role"],
        "home": str(tmp_path / "extra"),
        "delegable": False,
    }
    roster_path.write_text(json.dumps(roster))
    assert not gate_policy.current(home)
    assert gate_policy.refresh(home)
    assert any(a.startswith("extra@") for a in written(tmp_path)["agents"])
    assert gate_policy.current(home)


def test_saving_grants_refreshes_the_policy(home, tmp_path):
    gate_policy.write(home)
    some = next(iter(json.loads((home / "roster.json").read_text())["agents"]))
    record = {"id": "g1", "agent": some, "path": str(tmp_path / "share")}
    grants.save_grants(home, [record])
    assert written(tmp_path)["grants"]["records"] == [record]
    assert gate_policy.current(home)


def test_refresh_never_raises(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(gate_policy.policy.POLICY_ENV, str(tmp_path / "gate.json"))
    assert gate_policy.refresh(tmp_path / "nowhere") is False
    assert "not refreshed" in capsys.readouterr().err
