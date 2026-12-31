# engine-release-install 4.1-4.3 (D7): what the engine writes into units,
# skill links and the gate policy names <opt>/engine/current, unresolved,
# when the instance adopts an engine; the running engine otherwise.

import json
from pathlib import Path
from types import SimpleNamespace

import gate_policy
import instance
import link_skills
import mail_deliver
import pytest
import release
import session_spend

ENTRY = {"commit": "c" * 40}


@pytest.fixture
def running_skill(tmp_path, monkeypatch):
    """A running engine with one skill: the real one ships none. Asked for
    before `adopted`, so the installed version holds it too."""
    engine = tmp_path / "running"
    (engine / "skills/demo").mkdir(parents=True)
    (engine / "skills/demo/SKILL.md").write_text("x\n")
    monkeypatch.setattr(instance, "ENGINE_HOME", engine)


@pytest.fixture
def adopted(tmp_path):
    """An instance whose release.json adopts engine 0.2.0, installed as a
    copy of the running engine's skills folder names."""
    home = tmp_path / "inst"
    home.mkdir()
    opt = tmp_path / "opt"
    version = opt / "engine/0.2.0"
    for name in instance._skills_under(instance.ENGINE_HOME):
        (version / "skills" / name).mkdir(parents=True)
        (version / "skills" / name / "SKILL.md").write_text("---\nname: x\n---\n")
    (version / "bin").mkdir(parents=True)
    (opt / "engine/current").symlink_to("0.2.0")
    data = {"opt": str(opt), "products": {"engine": {**ENTRY, "version": "0.2.0"}}}
    (home / "release.json").write_text(json.dumps(data))
    return {"home": home, "current": opt / "engine/current", "opt": opt}


def test_stable_dir_is_current_unresolved(adopted):
    path = adopted["home"] / "release.json"
    got = release.stable_dir("engine", Path("/running"), path)
    assert got == adopted["current"] and got.is_symlink()


def test_stable_dir_falls_back_to_the_running_engine(tmp_path, adopted):
    running = Path("/running")
    assert release.stable_dir("engine", running, tmp_path / "none.json") == running
    assert release.stable_dir("gate", running, adopted["home"] / "release.json") == running  # fmt: skip
    bad = tmp_path / "bad.json"
    bad.write_text("{")
    assert release.stable_dir("engine", running, bad) == running
    # A broken current must not leave units naming nothing.
    adopted["current"].unlink()
    adopted["current"].symlink_to("0.9.9")
    assert release.stable_dir("engine", running, adopted["home"] / "release.json") == running  # fmt: skip


def test_stable_dir_follows_a_dev_checkout(tmp_path, adopted):
    path = adopted["home"] / "release.json"
    data = release.read(path)
    data["products"]["engine"]["dev"] = str(tmp_path)
    release.write(data, path)
    assert release.stable_dir("engine", Path("/running"), path) == tmp_path


def test_without_release_json_paths_stay_the_running_engine(running_skill, tmp_path):
    assert instance.engine_dir(tmp_path) == instance.ENGINE_HOME
    sources = instance.skill_sources(tmp_path)
    engine = [s.folder for s in sources.values() if s.source == "engine"]
    assert engine and all(f.parent == instance.ENGINE_HOME / "skills" for f in engine)


def test_engine_skills_link_through_current(running_skill, adopted):
    sources = instance.skill_sources(adopted["home"])
    engine = [s.folder for s in sources.values() if s.source == "engine"]
    assert engine and all(f.parent == adopted["current"] / "skills" for f in engine)
    roots = instance.skill_roots(adopted["home"])
    # Both: links made before adoption point into the running engine.
    assert roots[-2:] == [adopted["current"] / "skills", instance.ENGINE_HOME / "skills"]  # fmt: skip


def test_link_agent_writes_current_and_relinks_a_resolved_link(
    running_skill, tmp_path, adopted
):
    name = min(instance._skills_under(instance.ENGINE_HOME))
    agent = tmp_path / "agent"
    folder = agent / ".claude/skills"
    folder.mkdir(parents=True)
    # Before adoption: a link to the version folder (or a checkout).
    (folder / name).symlink_to(adopted["current"].resolve() / "skills" / name)
    wanted = {name: adopted["current"] / "skills" / name}
    roots = instance.skill_roots(adopted["home"])
    assert link_skills.link_problems(agent, wanted) == [f"{name}: points elsewhere"]
    assert link_skills.link_agent(agent, wanted, roots) == [f"linked {name}"]
    assert (folder / name).readlink() == adopted["current"] / "skills" / name
    assert link_skills.link_problems(agent, wanted) == []
    assert link_skills.link_agent(agent, wanted, roots) == []


def test_units_name_current(tmp_path, adopted, monkeypatch):
    fake = SimpleNamespace(home=adopted["home"], data={}, unit_prefix=lambda: "acme")
    monkeypatch.setattr(instance, "current", lambda: fake)
    units = tmp_path / "units"
    session_spend.install(units, lambda argv, **kw: None)
    mail_deliver.install(fake, units, lambda argv, **kw: None)
    bin_dir = adopted["current"] / "bin"
    for unit, script in (
        (session_spend.SERVICE_UNIT, "session_spend.py"),
        ("acme-mail.service", "mail_deliver.py"),
    ):
        assert f"{bin_dir / script}" in (units / unit).read_text()


def test_the_gate_policy_names_the_engine_through_current(adopted):
    assert gate_policy.mailbox_script(adopted["home"]).parent == adopted["current"] / "bin"  # fmt: skip


def test_the_bin_link_fix_names_current(adopted, monkeypatch):
    loaded = SimpleNamespace(home=adopted["home"], data={"orgs": {}})
    monkeypatch.setattr(instance, "current", lambda: loaded)
    (problem,) = instance.check()
    assert problem.endswith(f"should be a symlink to {adopted['current'] / 'bin'}")
    # A link to current passes: it resolves to the running engine's bin only
    # when that is the adopted one, so point ENGINE_HOME at the version.
    (adopted["home"] / "bin").symlink_to(adopted["current"] / "bin")
    monkeypatch.setattr(instance, "ENGINE_HOME", adopted["current"].resolve())
    assert instance.check() == []


def test_the_policys_regenerate_command_names_current(tmp_path, adopted):
    # The command is inside the policy: from the checkout or from the
    # install it must be the same text, or the doctor calls it stale.
    assert gate_policy.regenerate(adopted["home"]) == (
        f"python3 {adopted['current'] / 'bin/gate_policy.py'} write"
    )
    assert gate_policy.regenerate(tmp_path) == gate_policy.REGENERATE
