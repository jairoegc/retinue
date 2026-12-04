import json
from pathlib import Path

import grant
import grants
import pytest

AGENT = "admin@personal"


@pytest.fixture
def inst(tmp_path: Path) -> dict:
    home = tmp_path / "instance"
    home.mkdir()
    roster = {"agents": {AGENT: {"home": str(tmp_path / "admin")}}}
    folder = tmp_path / "share/Purchases"
    folder.mkdir(parents=True)
    return {"home": home, "roster": roster, "folder": folder}


def add(inst: dict, path=None, routine=None) -> dict:
    return grant.add_grant(
        inst["home"],
        inst["roster"],
        AGENT,
        Path(path or inst["folder"]),
        routine,
        "2026-10-21",
    )


def test_add_records_a_grant_with_a_slug_id(inst):
    record = add(inst)
    assert record == {
        "id": "admin-purchases",
        "agent": AGENT,
        "path": str(inst["folder"]),
        "added": "2026-10-21",
    }
    assert grants.load_grants(inst["home"]) == [record]


def test_add_with_routine_scopes_it(inst):
    record = add(inst, routine="reports")
    assert record["routine"] == "reports"
    assert record["id"] == "admin-purchases-reports"


def test_unknown_agent_is_refused(inst):
    with pytest.raises(grants.GrantError, match="Unknown agent"):
        grant.add_grant(
            inst["home"], inst["roster"], "x@y", inst["folder"], None, "2026-10-21"
        )


def test_missing_path_is_refused(inst):
    with pytest.raises(grants.GrantError, match="does not exist"):
        add(inst, path=inst["folder"] / "nope")


def test_duplicate_is_refused(inst):
    add(inst)
    with pytest.raises(grants.GrantError, match="already"):
        add(inst)


def test_remove_deletes_by_id_and_unknown_id_is_refused(inst):
    add(inst)
    grant.remove_grant(inst["home"], "admin-purchases")
    assert grants.load_grants(inst["home"]) == []
    with pytest.raises(grants.GrantError, match="No grant"):
        grant.remove_grant(inst["home"], "admin-purchases")


def test_list_lines_show_agent_path_routine_and_date(inst):
    add(inst, routine="reports")
    lines = grant.describe(grants.load_grants(inst["home"]))
    expected = (
        f"admin-purchases-reports  {AGENT}  {inst['folder']}  "
        "routine reports  added 2026-10-21"
    )
    assert lines == [expected]


def test_file_is_plain_json(inst):
    add(inst)
    data = json.loads((inst["home"] / grants.GRANTS_FILE).read_text())
    assert list(data) == ["grants"]
