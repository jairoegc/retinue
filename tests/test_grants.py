import json
from pathlib import Path

import grants
import pytest

AGENT = "admin@personal"


@pytest.fixture
def setup(tmp_path: Path) -> dict:
    home = tmp_path / "repo/agents/admin"
    home.mkdir(parents=True)
    purchases = tmp_path / "share/Purchases"
    (purchases / "2026").mkdir(parents=True)
    (tmp_path / "share/Purchases-old").mkdir()
    (tmp_path / "share/Contratos").mkdir()
    roster = {
        "agents": {
            "chief@personal": {"home": str(tmp_path / "chief"), "role": "orchestrator"},
            AGENT: {"home": str(home), "role": "admin"},
        }
    }
    records = [
        {"id": "purchases", "agent": AGENT, "path": str(purchases), "added": "x"},
        {
            "id": "contratos",
            "agent": AGENT,
            "path": str(tmp_path / "share/Contratos"),
            "routine": "legal",
            "added": "x",
        },
    ]
    return {"root": tmp_path, "home": home, "roster": roster, "grants": records}


def denial(setup: dict, target, routine=None, agent=AGENT):
    return grants.write_denial(
        agent, Path(target), routine, setup["roster"], setup["grants"], "chief@personal"
    )


def test_write_inside_a_grant_is_allowed(setup):
    assert denial(setup, setup["root"] / "share/Purchases/2026/a.xlsx") is None


def test_write_in_own_home_is_allowed(setup):
    assert denial(setup, setup["home"] / "drafts/x.md") is None


def test_write_outside_every_grant_is_denied_naming_the_path(setup):
    target = setup["root"] / "share/Other/x.docx"
    reason = denial(setup, target)
    assert str(target) in reason
    assert "no grant" in reason


def test_prefix_lookalike_is_denied(setup):
    assert denial(setup, setup["root"] / "share/Purchases-old/x.xlsx")


def test_relative_escape_is_denied(setup):
    assert denial(setup, setup["root"] / "share/Purchases/../Contratos/x.docx")


def test_symlink_escape_is_denied(setup):
    link = setup["root"] / "share/Purchases/2026/out"
    link.symlink_to(setup["root"] / "share/Contratos")
    assert denial(setup, link / "x.docx")


def test_routine_scoped_grant_needs_its_routine(setup):
    target = setup["root"] / "share/Contratos/x.docx"
    assert denial(setup, target) is not None
    assert denial(setup, target, routine="other") is not None
    assert denial(setup, target, routine="legal") is None


def test_orchestrator_is_exempt(setup):
    target = setup["root"] / "anywhere/x"
    assert denial(setup, target, agent="chief@personal") is None


def test_missing_grants_file_means_no_grants(tmp_path):
    assert grants.load_grants(tmp_path) == []


def test_corrupt_grants_file_raises(tmp_path):
    (tmp_path / grants.GRANTS_FILE).write_text("{nope")
    with pytest.raises(grants.GrantError):
        grants.load_grants(tmp_path)


def test_agent_for_dir_matches_home_and_subfolders(setup):
    roster = setup["roster"]
    assert grants.agent_for_dir(setup["home"], roster) == AGENT
    assert grants.agent_for_dir(setup["home"] / "drafts", roster) == AGENT
    assert grants.agent_for_dir(setup["root"] / "elsewhere", roster) is None


def test_an_implicit_agent_gets_no_grant(tmp_path):
    # Mail and spawn name an unrecruited repo `<repo>@<org>`; grant coverage
    # still reads roster homes only, so no grant ever applies to it.
    from addressing import Directory

    root = tmp_path / "repo"
    (root / "acme/vision-app").mkdir(parents=True)
    roster = {"agents": {}}
    found = Directory(roster, root, ["acme"]).folder_agent(root / "acme/vision-app")
    assert found.id == "vision-app@acme" and found.implicit
    assert grants.agent_for_dir(root / "acme/vision-app", roster) is None


def test_load_grants_reads_records(tmp_path):
    record = {"id": "a", "agent": AGENT, "path": "/x", "added": "t"}
    (tmp_path / grants.GRANTS_FILE).write_text(json.dumps({"grants": [record]}))
    assert grants.load_grants(tmp_path) == [record]
