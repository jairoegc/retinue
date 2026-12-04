from pathlib import Path

import instance
import link_skills
import pytest


@pytest.fixture
def world(tmp_path: Path) -> dict:
    engine = tmp_path / "engine/skills"
    for name in ("ledger", "other"):
        (engine / name).mkdir(parents=True)
        (engine / name / "SKILL.md").write_text("x\n")
    home = tmp_path / "agent"
    (home / ".git/info").mkdir(parents=True)
    return {"engine": engine, "home": home}


def wanted(world, names):
    return {name: world["engine"] / name for name in names}


def link(world, names, roots=None):
    roots = [world["engine"]] if roots is None else roots
    return link_skills.link_agent(world["home"], wanted(world, names), roots)


def test_creates_the_link_and_excludes_it_from_git(world):
    assert link(world, ["ledger"]) == ["linked ledger"]
    target = world["home"] / ".claude/skills/ledger"
    assert target.is_symlink()
    assert target.resolve() == (world["engine"] / "ledger").resolve()
    exclude = (world["home"] / ".git/info/exclude").read_text()
    assert exclude.count("/.claude/skills/ledger") == 1


def test_second_run_changes_nothing(world):
    link(world, ["ledger"])
    before = (world["home"] / ".git/info/exclude").read_text()
    assert link(world, ["ledger"]) == []
    assert (world["home"] / ".git/info/exclude").read_text() == before


def test_a_real_folder_is_never_replaced(world):
    real = world["home"] / ".claude/skills/ledger"
    real.mkdir(parents=True)
    (real / "SKILL.md").write_text("mine\n")
    with pytest.raises(link_skills.LinkError, match="real folder"):
        link(world, ["ledger"])
    assert (real / "SKILL.md").read_text() == "mine\n"


def test_a_link_pointing_elsewhere_is_repointed(world, tmp_path):
    skills = world["home"] / ".claude/skills"
    skills.mkdir(parents=True)
    (skills / "ledger").symlink_to(tmp_path)
    assert link(world, ["ledger"]) == ["linked ledger"]
    assert (skills / "ledger").resolve() == (world["engine"] / "ledger").resolve()


def test_stale_engine_links_are_removed_and_own_skills_kept(world):
    link(world, ["ledger", "other"])
    own = world["home"] / ".claude/skills/supplies-list"
    own.mkdir()
    assert link(world, ["ledger"]) == ["removed other"]
    assert not (world["home"] / ".claude/skills/other").exists()
    assert own.is_dir()


def test_check_reports_missing_broken_and_foreign_links(world, tmp_path):
    assert link_skills.link_problems(world["home"], wanted(world, ["ledger"])) == [
        "ledger: missing"
    ]
    skills = world["home"] / ".claude/skills"
    skills.mkdir(parents=True)
    (skills / "ledger").symlink_to(tmp_path / "gone")
    assert link_skills.link_problems(world["home"], wanted(world, ["ledger"])) == [
        "ledger: broken"
    ]
    (skills / "ledger").unlink()
    (skills / "ledger").symlink_to(tmp_path)
    assert link_skills.link_problems(world["home"], wanted(world, ["ledger"])) == [
        "ledger: points elsewhere"
    ]


def make_source_skill(tmp_path, name):
    # A skill in another known source (an instance's skills/, say).
    folder = tmp_path / "inst/skills" / name
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("x\n")
    return folder


def test_engine_link_is_repointed_to_another_source(world, tmp_path):
    link(world, ["ledger"])
    other_copy = make_source_skill(tmp_path, "ledger")
    roots = [other_copy.parent, world["engine"]]
    actions = link_skills.link_agent(world["home"], {"ledger": other_copy}, roots)
    assert actions == ["linked ledger"]
    target = world["home"] / ".claude/skills/ledger"
    assert target.resolve() == other_copy.resolve()
    assert link_skills.link_problems(world["home"], {"ledger": other_copy}) == []


def test_link_still_on_the_engine_copy_points_elsewhere(world, tmp_path):
    link(world, ["ledger"])
    other_copy = make_source_skill(tmp_path, "ledger")
    assert link_skills.link_problems(world["home"], {"ledger": other_copy}) == [
        "ledger: points elsewhere"
    ]


def test_stale_link_into_a_known_source_is_removed(world, tmp_path):
    other_copy = make_source_skill(tmp_path, "invoices")
    roots = [other_copy.parent, world["engine"]]
    link_skills.link_agent(world["home"], {"invoices": other_copy}, roots)
    assert link_skills.link_agent(world["home"], {}, roots) == ["removed invoices"]


def test_link_into_an_unknown_folder_is_left_alone(world, tmp_path):
    # A retired pack's folder, or another repo's skills: not ours to remove.
    other_copy = make_source_skill(tmp_path, "invoices")
    skills = world["home"] / ".claude/skills"
    skills.mkdir(parents=True)
    (skills / "invoices").symlink_to(other_copy)
    (skills / "shared").symlink_to(Path("../../elsewhere/shared"))
    assert link(world, []) == []
    assert (skills / "invoices").is_symlink()
    assert (skills / "shared").is_symlink()


def test_unknown_engine_skill_fails_the_roster():
    roster = {"agents": {"a@x": {"skills": ["expense"]}}}
    with pytest.raises(instance.InstanceError, match="a@x.*expense"):
        instance.validate_skills(roster)


# An agent repo's own skills/<name>/SKILL.md (dissolve-packs): after the
# instance, before the engine, for that agent only.


def own_skill(home: Path, name: str) -> Path:
    folder = home / "skills" / name
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("x\n")
    return folder


def test_an_agents_own_skill_is_known_to_that_agent_only(tmp_path):
    mine = tmp_path / "mine"
    own_skill(mine, "ledger-own")
    roster = {"agents": {
        "a@x": {"home": str(mine), "skills": ["ledger-own"]},
        "b@x": {"home": str(tmp_path / "other"), "skills": ["ledger-own"]},
    }}  # fmt: skip
    with pytest.raises(instance.InstanceError, match="b@x.*ledger-own"):
        instance.validate_skills(roster)
    del roster["agents"]["b@x"]
    instance.validate_skills(roster)


def test_an_agents_own_skill_wins_over_the_engine_not_the_instance(tmp_path):
    mine = tmp_path / "mine"
    folder = own_skill(mine, "ledger")
    engine = instance.SkillSource(tmp_path / "engine/skills/ledger", "engine")
    merged = instance.agent_skill_sources({"ledger": engine}, mine)
    assert merged["ledger"] == instance.SkillSource(folder, "agent")
    kept = instance.SkillSource(tmp_path / "inst/skills/ledger", "instance")
    assert instance.agent_skill_sources({"ledger": kept}, mine)["ledger"] == kept


def test_a_shared_link_moves_to_the_agents_own_skill(world, tmp_path):
    other_copy = make_source_skill(tmp_path, "invoices")
    roots = [other_copy.parent, world["engine"]]
    link_skills.link_agent(world["home"], {"invoices": other_copy}, roots)
    folder = own_skill(world["home"], "invoices")
    actions = link_skills.link_agent(world["home"], {"invoices": folder}, roots)
    assert actions == ["linked invoices"]
    assert (world["home"] / ".claude/skills/invoices").resolve() == folder.resolve()
