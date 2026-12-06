import json
import subprocess
from pathlib import Path

import pytest
import recruit

GATE_SETTINGS = {
    "hooks": {
        "PreToolUse": [
            {"matcher": "*", "hooks": [
                {"type": "command", "command": "python3 /g/guard_secrets.py"}]},
            {"matcher": "mcp__.*|Bash", "hooks": [
                {"type": "command", "command": "python3 /g/guard_external_writes.py"}]},
        ],
        "UserPromptSubmit": [
            {"hooks": [{"type": "command", "command": "python3 /g/record_approval.py"}]}
        ],
    }
}  # fmt: skip


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "repo"


@pytest.fixture
def repo(root: Path) -> Path:
    path = root / "acme/vision-app"
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path


# --[ target ]----------------------------------------------------------------


def test_org_comes_from_the_path(repo, root):
    assert recruit.check_target(repo, root) == "acme"


def test_path_outside_the_root_is_refused(tmp_path, root):
    outside = tmp_path / "elsewhere/app"
    outside.mkdir(parents=True)
    with pytest.raises(recruit.RecruitError, match="repo root"):
        recruit.check_target(outside, root)


def test_folder_that_is_not_a_git_repo_is_refused(root):
    plain = root / "acme/notes"
    plain.mkdir(parents=True)
    with pytest.raises(recruit.RecruitError, match="git repo"):
        recruit.check_target(plain, root)


# --[ roster ]----------------------------------------------------------------


def test_developer_entry_has_no_persona_and_read_only_delegation(repo):
    entry = recruit.roster_entry(repo, "acme", "Plate reader")
    assert entry["role"] == "developer"
    assert "persona" not in entry
    dev = recruit.INSTANCE.catalog["developer"]
    assert entry["allowed_tools"] == list(dev.allowed_tools)
    assert entry["max_turns"] == dev.max_turns
    assert entry["delegable"] is True and "phone" not in entry


def test_new_agent_is_added(repo):
    roster = {"agents": {}}
    agent_id = recruit.add_to_roster(roster, repo, "acme", "Plate reader")
    assert agent_id == "vision-app@acme"
    assert roster["agents"]["vision-app@acme"]["role"] == "developer"


def test_recruiting_again_keeps_the_entry(repo):
    roster = {"agents": {}}
    recruit.add_to_roster(roster, repo, "acme", "Plate reader")
    roster["agents"]["vision-app@acme"]["max_turns"] = 40  # tuned by hand
    recruit.add_to_roster(roster, repo, "acme", "Other words")
    assert roster["agents"]["vision-app@acme"]["max_turns"] == 40
    assert len(roster["agents"]) == 1


def test_clashing_id_for_another_repo_is_refused(repo, root):
    roster = {"agents": {"vision-app@acme": {"home": str(root / "acme/other")}}}
    with pytest.raises(recruit.RecruitError, match="already"):
        recruit.add_to_roster(roster, repo, "acme", "x")


# --[ manifest: freeze at recruit ]-------------------------------------------


def manifest_repo(repo: Path, **data) -> "recruit.agent_manifest.Manifest":
    (repo / "bin").mkdir(exist_ok=True)
    (repo / "bin/send.py").write_text("")
    body = {"schema": 1, "name": repo.name, "role": "admin",
            "description": "Office work",
            "defaults": {"toolsets": ["mail-draft"], "max_turns": 30},
            "gated_scripts": {"bin/send.py": ["list"]}, **data}  # fmt: skip
    (repo / "agent.json").write_text(json.dumps(body))
    return recruit.agent_manifest.load(repo)


def test_manifest_is_copied_into_the_entry(repo):
    roster = {"agents": {}}
    recruit.add_to_roster(roster, repo, "acme", "", manifest_repo(repo))
    entry = roster["agents"]["vision-app@acme"]
    assert entry["role"] == "admin" and entry["description"] == "Office work"
    assert entry["toolsets"] == ["mail-draft"] and entry["max_turns"] == 30
    assert entry["gated_scripts"] == {"bin/send.py": ["list"]}
    assert entry["delegable"] is True and "allowed_tools" not in entry


def test_recruiting_again_refreshes_only_the_manifest_keys(repo):
    roster = {"agents": {}}
    recruit.add_to_roster(roster, repo, "acme", "", manifest_repo(repo))
    entry = roster["agents"]["vision-app@acme"]
    entry["providers"] = ["subscription"]  # the operator's
    changed = manifest_repo(repo, defaults={"max_turns": 50})
    recruit.add_to_roster(roster, repo, "acme", "", changed)
    assert entry["max_turns"] == 50 and "toolsets" not in entry
    assert entry["providers"] == ["subscription"]


def test_recruiting_an_agent_named_apart_from_its_repo_refreshes_it(repo):
    # An agent whose id is not its repo's name: no second entry.
    roster = {"agents": {"fleet@acme": {"role": "admin", "home": str(repo),
                                        "org": "acme", "providers": ["local"]}}}  # fmt: skip
    agent_id = recruit.add_to_roster(roster, repo, "acme", "", manifest_repo(repo))
    assert agent_id == "fleet@acme" and list(roster["agents"]) == ["fleet@acme"]
    entry = roster["agents"]["fleet@acme"]
    assert entry["max_turns"] == 30 and entry["providers"] == ["local"]


def test_role_flags_are_copied_and_dropped_with_the_manifest(repo):
    flags = {"persona": True, "devtask": False, "always_on": False}
    (repo / "ROLE.md").write_text("# Role\n")
    roster = {"agents": {}}
    own = manifest_repo(repo, role=None, role_md="ROLE.md", role_flags=flags)
    recruit.add_to_roster(roster, repo, "acme", "", own)
    entry = roster["agents"]["vision-app@acme"]
    assert entry["role"] == repo.name and entry["role_flags"] == flags
    recruit.add_to_roster(
        roster, repo, "acme", "", manifest_repo(repo, role=None, role_md="ROLE.md")
    )
    assert "role_flags" not in entry


def test_manifest_role_must_be_in_the_catalog(repo):
    with pytest.raises(recruit.RecruitError, match="not in the catalog"):
        recruit.check_manifest_role(manifest_repo(repo, role="nonesuch"))


# --[ gate hooks ]------------------------------------------------------------


def test_hooks_are_merged_keeping_existing_keys():
    local = {"permissions": {"allow": ["Bash(make:*)"]}}
    merged = recruit.merge_hooks(local, GATE_SETTINGS)
    assert merged["permissions"] == {"allow": ["Bash(make:*)"]}
    assert merged["hooks"]["UserPromptSubmit"]


def test_merging_twice_adds_no_duplicate():
    once = recruit.merge_hooks({}, GATE_SETTINGS)
    twice = recruit.merge_hooks(once, GATE_SETTINGS)
    assert twice == once


def test_merge_into_an_existing_matcher_group_keeps_its_hooks():
    local = {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [
        {"type": "command", "command": "./lint.sh"}]}]}}  # fmt: skip
    merged = recruit.merge_hooks(local, GATE_SETTINGS)
    star = next(g for g in merged["hooks"]["PreToolUse"] if g["matcher"] == "*")
    commands = [h["command"] for h in star["hooks"]]
    assert commands == ["./lint.sh", "python3 /g/guard_secrets.py"]


def test_install_writes_settings_and_exclude_and_leaves_git_clean(repo, tmp_path):
    gate = tmp_path / "gate-settings.json"
    gate.write_text(json.dumps(GATE_SETTINGS))
    written = recruit.install_gate(repo, gate, required=("guard_secrets.py",))
    assert written == repo / ".claude/settings.local.json"
    status = subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert status == ""


def test_install_refuses_when_the_gate_would_be_incomplete(repo, tmp_path):
    gate = tmp_path / "gate-settings.json"
    gate.write_text(json.dumps(GATE_SETTINGS))
    with pytest.raises(recruit.RecruitError, match="missing_hook.py"):
        recruit.install_gate(repo, gate, required=("missing_hook.py",))
    assert not (repo / ".claude/settings.local.json").exists()


def test_exclude_line_is_added_once(repo):
    recruit.ensure_excluded(repo, ".claude/settings.local.json")
    recruit.ensure_excluded(repo, ".claude/settings.local.json")
    exclude = (repo / ".git/info/exclude").read_text()
    assert exclude.count(".claude/settings.local.json") == 1


# --[ org onboarding ]--------------------------------------------------------


def test_org_without_onboarding_key_is_not_asked_yet():
    assert recruit.onboarding_status({"orgs": {"acme": {}}}, "acme") == "not asked"
    assert recruit.onboarding_status({"orgs": {}}, "newco") == "not asked"


def test_none_is_recorded_as_asked_and_empty():
    data = {"orgs": {}}
    recruit.record_onboarding(data, "acme", "none", None)
    assert recruit.onboarding_status(data, "acme") == "none"


def test_onboarding_and_base_are_recorded_without_touching_other_keys():
    data = {"orgs": {"acme": {"ip": "private"}}}
    recruit.record_onboarding(
        data, "acme", "onboard-dev@~/repo/acme/dev-context", "dev"
    )
    assert data["orgs"]["acme"] == {
        "ip": "private",
        "onboarding": {"skill": "onboard-dev", "source": "~/repo/acme/dev-context"},
        "base_branch": "dev",
    }


def test_onboarding_without_a_source_records_the_skill_only():
    data = {"orgs": {}}
    recruit.record_onboarding(data, "acme", "onboard-dev", None)
    assert data["orgs"]["acme"] == {"onboarding": {"skill": "onboard-dev"}}


@pytest.mark.parametrize("answer", ["", "@src", "skill@"])
def test_malformed_onboarding_is_refused(answer):
    with pytest.raises(recruit.RecruitError, match="<skill>"):
        recruit.record_onboarding({"orgs": {}}, "acme", answer, None)


def test_an_old_lifecycle_record_is_refused_naming_the_migration():
    old = {"orgs": {"acme": {"lifecycle": "none"}}}
    with pytest.raises(recruit.RecruitError, match="migrate_onboarding.py --apply"):
        recruit.onboarding_status(old, "acme")
    with pytest.raises(recruit.RecruitError, match="migrate_onboarding.py --apply"):
        recruit.record_onboarding(old, "acme", "none", None)


def test_the_lifecycle_flag_is_refused_naming_its_replacement(repo, caplog):
    assert recruit.main([str(repo), "--lifecycle", "none"]) == 1
    assert "--onboarding" in caplog.text


def test_recruit_exits_non_zero_when_its_post_check_is_red(monkeypatch, repo):
    monkeypatch.setattr(
        recruit, "recruit", lambda *a: ("vision-app@acme", "acme", "none")
    )
    monkeypatch.setattr(recruit.doctor, "post_check", lambda areas, agent=None: 2)
    assert recruit.main([str(repo)]) == 1
    monkeypatch.setattr(recruit.doctor, "post_check", lambda areas, agent=None: 1)
    assert recruit.main([str(repo)]) == 0  # amber is reported, not fatal


# --[ what a manifest recruit leaves behind ]------------------------------------


def test_a_new_manifest_agent_gets_the_keys_the_roster_owns(repo):
    roster = {"agents": {}, "org_providers": {"acme": ["local", "subscription"]}}
    recruit.add_to_roster(
        roster, repo, "acme", "", manifest_repo(repo, owns=["scratch"])
    )
    entry = roster["agents"]["vision-app@acme"]
    assert entry["reads"] == []
    assert entry["writes"] == [f"{recruit.home_path(repo)}/scratch"]
    assert entry["provider"] == "subscription"
    assert entry["providers"] == ["local", "subscription"]


def test_an_org_without_a_provider_order_gets_no_providers_key(repo):
    roster = {"agents": {}}
    recruit.add_to_roster(roster, repo, "acme", "", manifest_repo(repo))
    assert "providers" not in roster["agents"]["vision-app@acme"]


@pytest.fixture
def recruit_world(monkeypatch, tmp_path, repo, root):
    from types import SimpleNamespace

    home = tmp_path / "inst"
    home.mkdir()
    (home / "instance.json").write_text(json.dumps({"orgs": {}}))
    roster_path = home / "roster.json"
    roster_path.write_text(json.dumps({"agents": {}}))
    monkeypatch.setattr(recruit, "INSTANCE_HOME", home)
    monkeypatch.setattr(recruit, "ROSTER_PATH", roster_path)
    monkeypatch.setattr(
        recruit,
        "INSTANCE",
        SimpleNamespace(
            repo_root=lambda: root,
            service=lambda name: {"settings": str(tmp_path / "gate.json")},
            catalog=recruit.INSTANCE.catalog,
        ),
    )
    monkeypatch.setattr(recruit, "install_gate", lambda *a, **k: None)
    monkeypatch.setattr(recruit.oc_org_config, "ensure", lambda *a: None)
    monkeypatch.setattr(recruit.oc_org_config, "ensure_mirror", lambda *a: None)
    monkeypatch.setattr(recruit, "finish_manifest_agent", lambda agent_id: None)
    return SimpleNamespace(home=home, roster=roster_path, refreshed=[])


def test_a_failed_policy_refresh_fails_the_recruit_naming_the_fix(
    recruit_world, monkeypatch, repo
):
    import gate_policy

    monkeypatch.setattr(gate_policy, "refresh", lambda home: False)
    with pytest.raises(recruit.RecruitError, match="gate_policy.py write"):
        recruit.recruit(repo, "", None, None)


def test_the_policy_is_refreshed_after_the_roster_is_written(
    recruit_world, monkeypatch, repo
):
    import gate_policy

    seen = []
    monkeypatch.setattr(
        gate_policy,
        "refresh",
        lambda home: seen.append(json.loads(recruit_world.roster.read_text())) or True,
    )
    recruit.recruit(repo, "", None, None)
    assert "vision-app@acme" in seen[0]["agents"]


def test_onboarding_is_not_recorded_for_an_agent_repo(
    recruit_world, monkeypatch, repo, caplog
):
    import gate_policy

    monkeypatch.setattr(gate_policy, "refresh", lambda home: True)
    manifest_repo(repo)
    recruit.recruit(repo, "", "none", None)
    data = json.loads((recruit_world.home / "instance.json").read_text())
    assert data == {"orgs": {}}
    assert "--onboarding ignored" in caplog.text


def test_onboarding_is_recorded_for_a_developer_repo(recruit_world, monkeypatch, repo):
    import gate_policy

    monkeypatch.setattr(gate_policy, "refresh", lambda home: True)
    recruit.recruit(repo, "", "none", None)
    data = json.loads((recruit_world.home / "instance.json").read_text())
    assert recruit.onboarding_status(data, "acme") == "none"
