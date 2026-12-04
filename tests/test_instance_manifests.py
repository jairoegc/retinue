import json
import shutil
from pathlib import Path

import instance
import pytest

EXAMPLE = Path(__file__).resolve().parent.parent / "instance.example"


@pytest.fixture
def inst(tmp_path: Path) -> Path:
    home = tmp_path / "instance"
    shutil.copytree(EXAMPLE, home)
    return home


def agent_repo(tmp_path: Path, manifest: dict, files: tuple = ("ROLE.md",)) -> Path:
    repo = tmp_path / "repos" / manifest.get("name", "sample")
    repo.mkdir(parents=True)
    for name in files:
        (repo / name).write_text("# Role\n")
    (repo / "agent.json").write_text(json.dumps(manifest))
    return repo


def set_agent(home: Path, agent_id: str, entry: dict) -> None:
    path = home / "roster.json"
    roster = json.loads(path.read_text())
    roster["agents"][agent_id] = entry
    path.write_text(json.dumps(roster))


def entry(repo: Path, **extra) -> dict:
    return {"home": str(repo), "org": "personal", "description": "x", **extra}


def test_role_carried_by_the_agent_repo(inst: Path, tmp_path: Path) -> None:
    repo = agent_repo(tmp_path, {"schema": 1, "name": "tally", "role_md": "ROLE.md",
                                 "persona": {"name": "Tally"}})  # fmt: skip
    set_agent(inst, "tally@personal", entry(repo, role="tally"))

    loaded = instance.load(inst)

    agent = loaded.agent("tally@personal")
    assert agent["role"] == "tally"
    assert loaded.catalog["tally"].role_md == repo / "ROLE.md"
    assert loaded.catalog["tally"].source == "agent:tally"
    assert loaded.role_flag(agent, "persona") is True
    assert loaded.manifests["tally@personal"].name == "tally"


def test_no_other_agent_can_use_an_agent_role(inst: Path, tmp_path: Path) -> None:
    repo = agent_repo(tmp_path, {"schema": 1, "name": "tally", "role_md": "ROLE.md"})
    set_agent(inst, "tally@personal", entry(repo, role="tally"))
    set_agent(inst, "copy@personal", entry(tmp_path, role="tally"))

    with pytest.raises(instance.InstanceError, match="belongs to tally@personal"):
        instance.load(inst)


def test_agent_role_named_like_a_catalog_role(inst: Path, tmp_path: Path) -> None:
    repo = agent_repo(tmp_path, {"schema": 1, "name": "admin", "role_md": "ROLE.md"})
    set_agent(inst, "own@personal", entry(repo, role="admin"))

    with pytest.raises(instance.InstanceError, match="shadow the catalog role 'admin'"):
        instance.load(inst)


def test_the_roster_must_name_the_role(inst: Path, tmp_path: Path) -> None:
    repo = agent_repo(tmp_path, {"schema": 1, "name": "sec", "role": "admin"}, files=())
    set_agent(inst, "sec@personal", entry(repo))

    with pytest.raises(instance.InstanceError, match="roster names role None"):
        instance.load(inst)


def test_roster_and_manifest_disagree_on_role(inst: Path, tmp_path: Path) -> None:
    repo = agent_repo(tmp_path, {"schema": 1, "name": "sec", "role": "admin"}, files=())
    set_agent(inst, "sec@personal", entry(repo, role="planner"))

    with pytest.raises(instance.InstanceError, match="roster names role 'planner'"):
        instance.load(inst)


# --- freeze at recruit: a manifest's defaults never reach the live roster ---


def test_manifest_defaults_are_not_merged_live(inst: Path, tmp_path: Path) -> None:
    repo = agent_repo(tmp_path, {"schema": 1, "name": "sec", "role": "admin",
                                 "description": "From the repo",
                                 "defaults": {"max_turns": 400, "tier": "smart",
                                              "toolsets": ["web-research"],
                                              "allowed_tools": ["Bash"]}},
                      files=())  # fmt: skip
    agent = entry(repo, role="admin")
    agent.pop("description")
    set_agent(inst, "sec@personal", agent)

    loaded = instance.load(inst)
    got = loaded.agent("sec@personal")
    admin = loaded.catalog["admin"]

    assert got.get("max_turns") == admin.max_turns
    assert "tier" not in got
    assert "web-research" not in got["toolsets"] or "web-research" in admin.toolsets
    assert got.get("allowed_tools") != ["Bash"]
    assert got["description"] == "From the repo"


def test_drift_names_each_changed_default(inst: Path, tmp_path: Path) -> None:
    repo = agent_repo(tmp_path, {"schema": 1, "name": "sec", "role": "admin",
                                 "defaults": {"max_turns": 40,
                                              "toolsets": ["a", "b"]}},
                      files=())  # fmt: skip
    set_agent(inst, "sec@personal", entry(repo, role="admin"))
    manifest = instance.load(inst).manifests["sec@personal"]

    assert (
        instance.manifest_drift(manifest, {"max_turns": 40, "toolsets": ["b", "a"]})
        == []
    )
    drift = instance.manifest_drift(manifest, {"max_turns": 20, "toolsets": ["a"]})
    assert {key for key, _, _ in drift} == {"max_turns", "toolsets"}


def test_broken_manifest_is_strict_by_default(inst: Path, tmp_path: Path) -> None:
    repo = agent_repo(tmp_path, {"schema": 1, "name": "sec", "role": "admin",
                                 "trusted_mcp": {}}, files=())  # fmt: skip
    set_agent(inst, "sec@personal", entry(repo, role="admin"))

    with pytest.raises(instance.InstanceError, match="trusted_mcp"):
        instance.load(inst)


def test_broken_manifest_leaves_the_agent_out_for_the_gate(
    inst: Path, tmp_path: Path
) -> None:
    repo = agent_repo(tmp_path, {"schema": 1, "name": "sec", "role": "admin",
                                 "trusted_mcp": {}}, files=())  # fmt: skip
    set_agent(inst, "sec@personal", entry(repo, role="admin"))

    loaded = instance.load(inst, lenient=True)

    assert "sec@personal" not in loaded.roster["agents"]
    assert "manifest is broken" in loaded.dropped_agents["sec@personal"]


def test_agent_without_role_or_manifest(inst: Path, tmp_path: Path) -> None:
    set_agent(inst, "bare@personal", entry(tmp_path / "nowhere"))

    with pytest.raises(instance.InstanceError, match="has no role"):
        instance.load(inst)


def test_show_names_each_source(inst: Path, tmp_path: Path) -> None:
    repo = agent_repo(tmp_path, {"schema": 1, "name": "sec", "role": "admin",
                                 "description": "repo text"}, files=())  # fmt: skip
    agent = entry(repo, role="admin", toolsets=["mail-draft"], max_turns=40)
    agent.pop("description")
    set_agent(inst, "sec@personal", agent)

    rows = instance.provenance(instance.load(inst), "sec@personal")

    assert ("role", "admin", "roster") in rows
    assert ("toolsets", "mail-draft", "roster") in rows
    assert ("max_turns", 40, "roster") in rows
    assert ("description", "repo text", "manifest") in rows


# An agent edits its own home, so its manifest must never stop the gate:
# every manifest problem leaves only that agent out in lenient mode.


def test_role_clashes_leave_only_that_agent_out_for_the_gate(
    inst: Path, tmp_path: Path
) -> None:
    shadow = agent_repo(tmp_path, {"schema": 1, "name": "admin", "role_md": "ROLE.md"})
    differs = agent_repo(
        tmp_path, {"schema": 1, "name": "sec", "role": "admin"}, files=()
    )
    owner = agent_repo(tmp_path, {"schema": 1, "name": "tally", "role_md": "ROLE.md"})
    set_agent(inst, "shadow@personal", entry(shadow, role="admin"))
    set_agent(inst, "sec@personal", entry(differs, role="planner"))
    set_agent(inst, "tally@personal", entry(owner, role="tally"))
    set_agent(inst, "copy@personal", entry(tmp_path, role="tally"))

    loaded = instance.load(inst, lenient=True)

    for agent_id in ("shadow@personal", "sec@personal", "copy@personal"):
        assert agent_id not in loaded.roster["agents"], agent_id
        assert agent_id in loaded.dropped_agents
    assert loaded.agent("tally@personal")["role"] == "tally"
    assert "shadow@personal" not in loaded.manifests


# --[ an agent owns a role the engine no longer ships (admin) ]---------------

FLAGS = {"persona": True, "devtask": False, "always_on": False}


def admin_repo(inst: Path, tmp_path: Path, flags=FLAGS) -> Path:
    # The example instance keeps an `admin` role of its own; a real admin
    # repo carries it instead, so it goes here.
    shutil.rmtree(inst / "roles/admin")
    return agent_repo(tmp_path, {"schema": 1, "name": "admin", "role_md": "ROLE.md",
                                 "role_flags": flags})  # fmt: skip


def test_admin_owns_its_role(inst: Path, tmp_path: Path) -> None:
    repo = admin_repo(inst, tmp_path)
    set_agent(inst, "admin@personal", entry(repo, role="admin", role_flags=FLAGS))

    loaded = instance.load(inst)

    agent = loaded.agent("admin@personal")
    assert agent["role"] == "admin"
    assert loaded.catalog["admin"].source == "agent:admin"
    assert loaded.catalog["admin"].role_md == repo / "ROLE.md"
    assert loaded.role_flag(agent, "persona") is True
    assert loaded.role_flag(agent, "devtask") is False
    assert loaded.role_flag(agent, "always_on") is False


def test_role_flags_come_from_the_roster_copy(inst: Path, tmp_path: Path) -> None:
    # The agent writes its own agent.json: a live devtask would make it a
    # developer. Only a recruit (the operator's act) carries the flag over.
    repo = admin_repo(inst, tmp_path, flags={**FLAGS, "devtask": True})
    set_agent(inst, "admin@personal", entry(repo, role="admin", role_flags=FLAGS))

    loaded = instance.load(inst)

    assert loaded.role_flag(loaded.agent("admin@personal"), "devtask") is False
    drift = instance.manifest_drift(
        loaded.manifests["admin@personal"], {"role_flags": FLAGS}
    )
    assert [key for key, _, _ in drift] == ["role_flags"]


def test_no_roster_copy_means_flags_off(inst: Path, tmp_path: Path) -> None:
    repo = admin_repo(inst, tmp_path)
    set_agent(inst, "admin@personal", entry(repo, role="admin"))

    loaded = instance.load(inst)

    assert loaded.role_flag(loaded.agent("admin@personal"), "persona") is False


def test_malformed_roster_flags_are_refused(inst: Path, tmp_path: Path) -> None:
    repo = admin_repo(inst, tmp_path)
    set_agent(inst, "admin@personal",
              entry(repo, role="admin", role_flags={"devtask": "yes"}))  # fmt: skip

    with pytest.raises(instance.InstanceError, match="role_flags"):
        instance.load(inst)
