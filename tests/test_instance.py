import json
import re
from pathlib import Path

import instance
import pytest

import roles

EXAMPLE = Path(__file__).resolve().parent.parent / "instance.example"


@pytest.fixture
def copy(tmp_path):
    # A writable copy of the example, for tests that break it.
    for source in EXAMPLE.rglob("*"):
        target = tmp_path / source.relative_to(EXAMPLE)
        if source.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())
    return tmp_path


def test_example_instance_loads():
    loaded = instance.load(EXAMPLE)
    assert loaded.orchestrator["display"]
    assert loaded.roster["agents"]


def test_shared_config_defaults_to_none_and_refuses_paths(monkeypatch):
    loaded = instance.load(EXAMPLE)
    assert loaded.shared_config() == ()
    # `load` may hand back an instance other modules hold: never leave a bad
    # value on it (monkeypatch restores `data` after the test).
    monkeypatch.setattr(loaded, "data", {**loaded.data, "shared_config": ["twg", "gh"]})
    assert loaded.shared_config() == ("twg", "gh")
    for bad in (["../x"], ["opencode"], [""], "twg"):
        monkeypatch.setattr(loaded, "data", {**loaded.data, "shared_config": bad})
        with pytest.raises(instance.InstanceError, match="shared_config"):
            loaded.shared_config()


def tracker_instance(copy, tracker):
    path = copy / "instance.json"
    config = json.loads(path.read_text())
    config["orgs"]["acme"]["tracker"] = tracker
    path.write_text(json.dumps(config))
    return instance.Instance(copy)


def test_tracker_declaration_does_not_authorize_hosted_access(copy):
    record = {"kind": "linear", "workspace": "sample", "teams": ["OPS"]}
    assert instance.Instance(copy).tracker("acme") is None
    loaded = tracker_instance(copy, record)
    assert loaded.tracker("acme") is None
    assert loaded.declared_tracker("acme") == record
    record["approved"] = {"by": "operator", "on": "2026-12-03"}
    assert tracker_instance(copy, record).tracker("acme") == record


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "other"},
        {"teams": "OPS"},
        {"approved": {"by": "operator", "on": "tomorrow"}},
    ],
)
def test_invalid_tracker_is_rejected_at_load(copy, bad):
    record = {"kind": "jira", "workspace": "sample", "teams": []} | bad
    with pytest.raises(instance.InstanceError, match=r"orgs\.acme\.tracker"):
        tracker_instance(copy, record)


def test_scoped_clis_default_to_none():
    assert instance.load(EXAMPLE).scoped_clis() == {}


def test_scoped_clis_load_with_known_orgs(copy):
    data = json.loads((copy / "instance.json").read_text())
    data["scoped_clis"] = {"twg": ["acme"]}
    (copy / "instance.json").write_text(json.dumps(data))
    assert instance.load(copy).scoped_clis() == {"twg": ["acme"]}


@pytest.mark.parametrize(
    "value, named",
    [
        ({"twg": ["acmee"]}, "'acmee' is not an org"),
        ({"twg": []}, "scoped_clis.twg"),
        ({"twg": "acme"}, "scoped_clis.twg"),
        ({"bin/twg": ["acme"]}, "scoped_clis.bin/twg"),
        (["twg"], "scoped_clis must be an object"),
    ],
)
def test_scoped_clis_refuse_bad_shapes(copy, value, named):
    data = json.loads((copy / "instance.json").read_text())
    data["scoped_clis"] = value
    (copy / "instance.json").write_text(json.dumps(data))
    with pytest.raises(instance.InstanceError, match=re.escape(named)):
        instance.load(copy)


def test_missing_pointer_is_refused_with_the_fix(tmp_path):
    with pytest.raises(instance.InstanceError, match="ln -s"):
        instance.resolve_pointer(tmp_path / "nowhere")


def test_broken_pointer_is_refused(tmp_path):
    pointer = tmp_path / "instance"
    pointer.symlink_to(tmp_path / "gone")
    with pytest.raises(instance.InstanceError, match="pointer"):
        instance.resolve_pointer(pointer)


def test_missing_required_key_is_named(copy):
    data = json.loads((copy / "instance.json").read_text())
    del data["unit_prefix"]
    (copy / "instance.json").write_text(json.dumps(data))
    with pytest.raises(instance.InstanceError, match="unit_prefix"):
        instance.load(copy)


def test_org_without_class_is_private(copy):
    data = json.loads((copy / "instance.json").read_text())
    data["orgs"]["newco"] = {}
    (copy / "instance.json").write_text(json.dumps(data))
    loaded = instance.load(copy)
    assert loaded.ip_class("newco") == "private"
    assert loaded.ip_class("never-listed") == "private"


def test_org_marked_public_stays_public(copy):
    data = json.loads((copy / "instance.json").read_text())
    data["orgs"]["oss"] = {"ip": "public"}
    (copy / "instance.json").write_text(json.dumps(data))
    assert instance.load(copy).ip_class("oss") == "public"


def test_unknown_agent_lists_the_valid_ones():
    with pytest.raises(instance.InstanceError, match="Valid"):
        instance.load(EXAMPLE).agent("nobody@nowhere")


def test_role_paths_are_expanded():
    gate = instance.load(EXAMPLE).service("gate")
    assert not gate["settings"].startswith("~")


def test_prompt_fills_fields_and_drops_one_trailing_newline(copy):
    (copy / "prompts/greeting.txt").write_text("Hi $name.\n")
    assert instance.load(copy).prompt("greeting", name="Ada") == "Hi Ada."


def test_prompt_with_a_missing_field_fails_loudly(copy):
    (copy / "prompts/greeting.txt").write_text("Hi $name.")
    with pytest.raises(KeyError):
        instance.load(copy).prompt("greeting")


# --[ toolsets ]--------------------------------------------------------------

ENGINE = Path(__file__).resolve().parent.parent


def roster_with(agent: dict, extra: dict | None = None) -> dict:
    roster = {"agents": {"a@x": agent}}
    if extra is not None:
        roster["toolsets"] = extra
    return roster


def test_toolsets_merge_with_explicit_tools_once_in_order():
    roster = instance.expand_toolsets(
        roster_with(
            {"allowed_tools": ["Read", "WebSearch"], "toolsets": ["web-research"]}
        )
    )
    assert roster["agents"]["a@x"]["allowed_tools"] == ["Read", "WebSearch", "WebFetch"]


def test_engine_path_is_substituted_for_a_bundle_tool():
    extra = {"stand-in": ["Bash(python3 {engine}/bin/stand_in.py:*)"]}
    roster = instance.expand_toolsets(roster_with({"toolsets": ["stand-in"]}, extra))
    roster = instance.expand_placeholders(roster)
    (tool,) = roster["agents"]["a@x"]["allowed_tools"]
    assert tool == f"Bash(python3 {ENGINE}/bin/stand_in.py:*)"


def test_engine_path_is_substituted_for_the_agents_own_tool():
    roster = instance.expand_placeholders(
        roster_with({"allowed_tools": ["Bash(python3 {engine}/bin/stand_in.py:*)"]})
    )
    (tool,) = roster["agents"]["a@x"]["allowed_tools"]
    assert tool == f"Bash(python3 {ENGINE}/bin/stand_in.py:*)"


def test_engine_path_is_substituted_for_a_role_default():
    catalog = {
        "stand-in": roles.Role(
            name="stand-in",
            source="engine",
            folder=Path("."),
            allowed_tools=("Bash(python3 {engine}/bin/stand_in.py:*)",),
        )
    }
    roster = instance.merge_role_defaults(roster_with({"role": "stand-in"}), catalog)
    roster = instance.expand_placeholders(roster)
    (tool,) = roster["agents"]["a@x"]["allowed_tools"]
    assert tool == f"Bash(python3 {ENGINE}/bin/stand_in.py:*)"


def test_the_discarded_attachment_bundle_is_unknown():
    with pytest.raises(instance.InstanceError, match="a@x.*mail-attach"):
        instance.expand_toolsets(roster_with({"toolsets": ["mail-attach"]}))


def test_instance_bundle_is_available():
    extra = {"admin-python": ["Bash(uv run:*)"]}
    roster = instance.expand_toolsets(
        roster_with({"toolsets": ["admin-python"]}, extra)
    )
    assert roster["agents"]["a@x"]["allowed_tools"] == ["Bash(uv run:*)"]


def test_unknown_toolset_names_agent_and_bundle():
    with pytest.raises(instance.InstanceError, match="a@x.*mail-raed"):
        instance.expand_toolsets(roster_with({"toolsets": ["mail-raed"]}))


def test_instance_may_not_redefine_an_engine_bundle():
    with pytest.raises(instance.InstanceError, match="office"):
        instance.expand_toolsets(roster_with({}, {"office": ["Bash"]}))


def test_no_engine_bundle_sends_replies_or_forwards():
    bundles = json.loads((ENGINE / "toolsets.json").read_text())
    tools = [tool.lower() for group in bundles.values() for tool in group]
    for tool in tools:
        action = tool.rsplit("__", 1)[-1]
        assert not ({"send", "reply", "forward"} & set(action.split("_"))) or (
            "draft" in action
        ), tool


def test_read_roster_expands(copy):
    roster = json.loads((copy / "roster.json").read_text())
    first = next(iter(roster["agents"]))
    roster["agents"][first]["toolsets"] = ["web-research"]
    (copy / "roster.json").write_text(json.dumps(roster))
    expanded = instance.read_roster(copy / "roster.json")
    assert "WebFetch" in expanded["agents"][first]["allowed_tools"]


# --[ claude config dir ]------------------------------------------------------


@pytest.fixture
def corp(copy):
    path = copy / "instance.json"
    data = json.loads(path.read_text())
    data["orgs"]["acme"]["claude_config_dir"] = "~/.claude-corp"
    path.write_text(json.dumps(data))
    return instance.load(copy)


def test_org_with_a_config_dir_gets_it_expanded(corp):
    assert corp.claude_config_dir("acme") == Path.home() / ".claude-corp"


def test_org_without_a_config_dir_gets_the_default(corp):
    assert corp.claude_config_dir("personal") == instance.DEFAULT_CLAUDE_DIR


def test_unknown_org_gets_the_default(corp):
    assert corp.claude_config_dir("nowhere") == instance.DEFAULT_CLAUDE_DIR


def test_agent_id_resolves_through_its_org(corp):
    assert corp.claude_config_dir_for("planner@acme") == Path.home() / ".claude-corp"


def test_every_configured_dir_is_listed_once_default_first(corp):
    assert corp.claude_config_dirs() == [
        instance.DEFAULT_CLAUDE_DIR,
        Path.home() / ".claude-corp",
    ]


# --[ the opencode binary ]----------------------------------------------------


def set_opencode(copy, block):
    data = json.loads((copy / "instance.json").read_text())
    if block is None:
        data.pop("opencode", None)
    else:
        data["opencode"] = block
    (copy / "instance.json").write_text(json.dumps(data))


def executable(tmp_path, name="opencode") -> Path:
    path = tmp_path / name
    path.write_text("#!/bin/sh\n")
    path.chmod(0o755)
    return path


def test_configured_binary_wins_over_path(copy, tmp_path, monkeypatch):
    configured = executable(tmp_path)
    monkeypatch.setattr(instance.shutil, "which", lambda name: "/somewhere/else")
    set_opencode(copy, {"bin": str(configured)})
    assert instance.load(copy).opencode_bin() == configured


def test_configured_binary_expands_a_home_path(copy, tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    binary = executable(home)
    monkeypatch.setenv("HOME", str(home))
    set_opencode(copy, {"bin": "~/opencode"})
    assert instance.load(copy).opencode_bin() == binary


def test_a_configured_binary_that_is_missing_is_refused_with_its_path(copy, tmp_path):
    set_opencode(copy, {"bin": str(tmp_path / "gone" / "opencode")})
    with pytest.raises(instance.InstanceError, match="gone/opencode"):
        instance.load(copy).opencode_bin()


def test_a_configured_binary_that_is_not_executable_is_refused(copy, tmp_path):
    path = tmp_path / "opencode"
    path.write_text("#!/bin/sh\n")
    path.chmod(0o644)
    set_opencode(copy, {"bin": str(path)})
    with pytest.raises(instance.InstanceError, match="not an executable"):
        instance.load(copy).opencode_bin()


def test_a_relative_configured_binary_is_refused(copy):
    set_opencode(copy, {"bin": "opencode"})
    with pytest.raises(instance.InstanceError, match="absolute"):
        instance.load(copy).opencode_bin()


def test_without_a_configured_binary_the_path_binary_wins(copy, monkeypatch):
    monkeypatch.setattr(
        instance.shutil, "which", lambda name: "/usr/local/bin/opencode"
    )
    set_opencode(copy, None)
    assert instance.load(copy).opencode_bin() == Path("/usr/local/bin/opencode")


def test_nothing_on_path_and_nothing_configured_is_none(copy, monkeypatch):
    monkeypatch.setattr(instance.shutil, "which", lambda name: None)
    set_opencode(copy, None)
    assert instance.load(copy).opencode_bin() is None


def test_a_null_bin_means_the_path_is_used(copy, monkeypatch):
    monkeypatch.setattr(instance.shutil, "which", lambda name: "/bin/opencode")
    set_opencode(copy, {"bin": None})
    assert instance.load(copy).opencode_bin() == Path("/bin/opencode")


def test_require_names_both_fixes_when_nothing_resolves(copy, monkeypatch):
    monkeypatch.setattr(instance.shutil, "which", lambda name: None)
    set_opencode(copy, None)
    loaded = instance.load(copy)
    with pytest.raises(instance.InstanceError) as caught:
        instance.require_opencode_bin(loaded)
    assert "opencode.bin" in str(caught.value)
    assert "PATH" in str(caught.value)


def test_the_bin_key_must_be_a_path(copy):
    set_opencode(copy, {"bin": 3})
    with pytest.raises(instance.InstanceError, match="opencode.bin"):
        instance.load(copy)


def test_the_opencode_block_must_be_an_object(copy):
    set_opencode(copy, "/usr/bin/opencode")
    with pytest.raises(instance.InstanceError, match="opencode"):
        instance.load(copy)


# --[ roles and services ]----------------------------------------------------


def add_agent(copy, agent_id, agent):
    roster = json.loads((copy / "roster.json").read_text())
    roster["agents"][agent_id] = agent
    (copy / "roster.json").write_text(json.dumps(roster))


def add_role(copy, name, manifest):
    folder = copy / "roles" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "role.json").write_text(json.dumps(manifest))


def test_unknown_agent_role_names_agent_and_lists_valid_roles(copy):
    add_agent(copy, "bad@x", {"role": "devloper", "home": "~/x", "org": "personal"})
    with pytest.raises(instance.InstanceError, match="bad@x") as exc:
        instance.load(copy)
    assert "devloper" in str(exc.value)
    assert "developer" in str(exc.value)


def test_role_defaults_union_toolsets_and_skills(copy, engine_skill):
    (copy / "skills" / "expenses").mkdir(parents=True)
    (copy / "skills" / "expenses" / "SKILL.md").write_text("# expenses\n")
    add_role(copy, "bookkeeper", {"toolsets": ["web-research"], "skills": ["demo"]})
    add_agent(
        copy,
        "fin@personal",
        {
            "role": "bookkeeper",
            "home": "~/f",
            "org": "personal",
            "toolsets": ["office"],
            "skills": ["expenses"],
        },
    )
    agent = instance.load(copy).agent("fin@personal")
    assert "WebFetch" in agent["allowed_tools"]
    assert "Skill" in agent["allowed_tools"]
    assert set(agent["skills"]) == {"expenses", "demo"}


def test_agent_tools_and_turns_win_over_role_defaults(copy):
    add_role(
        copy, "auditor", {"allowed_tools": ["Read", "Grep", "Glob"], "max_turns": 10}
    )
    add_agent(
        copy,
        "aud@personal",
        {
            "role": "auditor",
            "home": "~/a",
            "org": "personal",
            "allowed_tools": ["Read"],
            "max_turns": 3,
        },
    )
    agent = instance.load(copy).agent("aud@personal")
    assert agent["allowed_tools"] == ["Read"]
    assert agent["max_turns"] == 3


def test_role_tools_and_turns_apply_when_agent_sets_none(copy):
    add_role(copy, "reader", {"allowed_tools": ["Read", "Grep"], "max_turns": 7})
    add_agent(copy, "rd@personal", {"role": "reader", "home": "~/r", "org": "personal"})
    agent = instance.load(copy).agent("rd@personal")
    assert agent["allowed_tools"] == ["Read", "Grep"]
    assert agent["max_turns"] == 7


def test_old_roles_key_is_refused_with_the_rename(copy):
    data = json.loads((copy / "instance.json").read_text())
    data["roles"] = data.pop("services")
    (copy / "instance.json").write_text(json.dumps(data))
    with pytest.raises(instance.InstanceError, match="renamed"):
        instance.load(copy)


def test_binding_to_an_agent_with_another_role_is_refused(copy):
    add_agent(
        copy, "notgate@personal", {"role": "docs", "home": "~/d", "org": "personal"}
    )
    data = json.loads((copy / "instance.json").read_text())
    data["services"]["gate"]["agent"] = "notgate@personal"
    (copy / "instance.json").write_text(json.dumps(data))
    with pytest.raises(instance.InstanceError, match="services.gate"):
        instance.load(copy)


def test_role_flag_reads_the_agents_role(copy):
    add_agent(copy, "dev@acme", {"role": "developer", "home": "~/d", "org": "acme"})
    loaded = instance.load(copy)
    agent = loaded.agent("dev@acme")
    assert loaded.role_flag(agent, "devtask") is True
    assert loaded.role_flag(agent, "persona") is False


def test_binding_without_an_agent_is_refused(copy):
    data = json.loads((copy / "instance.json").read_text())
    del data["services"]["gate"]["agent"]
    (copy / "instance.json").write_text(json.dumps(data))
    with pytest.raises(instance.InstanceError, match="services.gate.*agent"):
        instance.load(copy)


# --[ org_of ]-----------------------------------------------------------------


def _org_tree(copy, tmp_path):
    root = tmp_path / "work"
    (root / "orga" / "plain" / ".wt-x").mkdir(parents=True)
    (root / "orgb" / "inner").mkdir(parents=True)
    data = json.loads((copy / "instance.json").read_text())
    data["repo_root"] = str(root)
    (copy / "instance.json").write_text(json.dumps(data))
    add_agent(copy, "o@outer", {"role": "developer", "home": str(root / "orga")})
    add_agent(
        copy, "i@inner", {"role": "developer", "home": str(root / "orga" / "plain")}
    )
    add_agent(copy, "nohome@orgz", {"role": "developer"})
    return root


def test_org_of_longest_agent_home_wins(copy, tmp_path):
    root = _org_tree(copy, tmp_path)
    loaded = instance.load(copy)
    assert loaded.org_of(root / "orga" / "plain" / ".wt-x") == "inner"
    assert loaded.org_of(root / "orga") == "outer"


def test_org_of_without_agent_home_uses_first_folder_under_repo_root(copy, tmp_path):
    root = _org_tree(copy, tmp_path)
    loaded = instance.load(copy)
    assert loaded.org_of(root / "orgb" / "inner") == "orgb"


def test_org_of_outside_repo_root_or_at_it_is_none(copy, tmp_path):
    root = _org_tree(copy, tmp_path)
    loaded = instance.load(copy)
    assert loaded.org_of(tmp_path / "elsewhere") is None
    assert loaded.org_of(root) is None


def test_org_of_agent_without_home_does_not_claim_the_cwd(copy, tmp_path):
    root = _org_tree(copy, tmp_path)
    loaded = instance.load(copy)
    assert loaded.org_of(root / "orgb" / "inner") != "orgz"


def test_check_refuses_a_persona_titles_that_is_not_a_boolean(copy, monkeypatch):
    # A string "true" would read as opted in; the check must refuse it.
    data = json.loads((copy / "instance.json").read_text())
    data["orgs"]["personal"]["persona_titles"] = "yes"
    (copy / "instance.json").write_text(json.dumps(data))
    monkeypatch.setattr(instance, "current", lambda: instance.Instance(copy))
    assert any("persona_titles" in problem for problem in instance.check())


def test_check_accepts_a_persona_titles_boolean(copy, monkeypatch):
    data = json.loads((copy / "instance.json").read_text())
    data["orgs"]["personal"]["persona_titles"] = False
    (copy / "instance.json").write_text(json.dumps(data))
    monkeypatch.setattr(instance, "current", lambda: instance.Instance(copy))
    assert not any("persona_titles" in problem for problem in instance.check())


# --[ retired packs and overrides ]--------------------------------------------


def set_instance_keys(copy, **keys):
    data = json.loads((copy / "instance.json").read_text())
    data.update(keys)
    (copy / "instance.json").write_text(json.dumps(data))


def test_no_overrides_key_means_none(copy):
    assert instance.load(copy).overrides == ()


@pytest.mark.parametrize("listed", [[], ["~/repo/agents/retinue-packs/fleet"]])
def test_a_packs_key_is_refused_naming_the_change(copy, listed):
    set_instance_keys(copy, packs=listed)
    with pytest.raises(
        instance.InstanceError, match="retired.*dissolve-packs.*agent.json"
    ):
        instance.load(copy)
    with pytest.raises(instance.InstanceError, match="dissolve-packs"):
        instance.load(copy, lenient=True)


def test_a_packs_key_is_refused_for_a_roster_read_alone(copy):
    set_instance_keys(copy, packs=[])
    with pytest.raises(instance.InstanceError, match="dissolve-packs"):
        instance.read_roster(copy / "roster.json")


def test_overrides_shape_is_checked(copy):
    set_instance_keys(copy, overrides=["fleet"])
    with pytest.raises(instance.InstanceError, match="'fleet'"):
        instance.load(copy)


def test_overrides_are_read(copy):
    set_instance_keys(copy, overrides=["skill:invoices", "role:scanner"])
    assert instance.load(copy).overrides == ("skill:invoices", "role:scanner")


@pytest.mark.parametrize(
    "tool",
    [
        "Bash(python3 {pack}/scripts/x.py:*)",
        "Bash(python3 {pack:scanner}/scripts/scan.py:*)",
    ],
)
def test_a_pack_placeholder_in_the_roster_names_the_agent(copy, tool):
    add_agent(copy, "r@acme", {
        "role": "docs", "home": "~/r", "org": "acme", "allowed_tools": [tool],
    })  # fmt: skip
    with pytest.raises(instance.InstanceError, match=r"r@acme.*packs are retired"):
        instance.load(copy)


def test_a_box_leaves_out_an_agent_whose_repo_it_hides(copy, monkeypatch):
    add_agent(copy, "scan@acme", {"role": "scanner", "home": "~/s", "org": "acme"})
    monkeypatch.setenv(instance.product.env("SESSION_BOX"), "1")

    loaded = instance.load(copy)

    assert "scan@acme" not in loaded.roster["agents"]
    assert "scan@acme" in loaded.dropped_agents


def test_a_box_leaves_out_who_shares_a_hidden_repos_role(copy, monkeypatch):
    add_agent(copy, "scan@acme", {"role": "scanner", "home": "~/s", "org": "acme"})
    add_agent(copy, "too@acme", {"role": "scanner", "home": str(copy), "org": "acme"})
    monkeypatch.setenv(instance.product.env("SESSION_BOX"), "1")

    assert "too@acme" in instance.load(copy).dropped_agents


def test_a_box_still_refuses_an_unknown_role_in_a_visible_repo(copy, monkeypatch):
    add_agent(copy, "scan@acme", {"role": "scanner", "home": str(copy), "org": "acme"})
    monkeypatch.setenv(instance.product.env("SESSION_BOX"), "1")

    with pytest.raises(instance.InstanceError, match="scan@acme.*Valid"):
        instance.load(copy)


def test_an_unknown_role_is_refused_with_the_valid_ones(copy):
    add_agent(copy, "scan@acme", {"role": "scanner", "home": "~/s", "org": "acme"})
    with pytest.raises(instance.InstanceError, match="scan@acme.*Valid"):
        instance.load(copy)


# --[ skill sources ]---------------------------------------------------------


def add_skill(base, name):
    folder = base / "skills" / name
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("x\n")
    return folder


def test_skill_from_the_instance_resolves_to_it(copy, engine_skill):
    invoices = add_skill(copy, "invoices")
    add_agent(copy, "fin@acme", {
        "role": "docs", "home": "~/f", "org": "acme", "skills": ["invoices"],
    })  # fmt: skip
    sources = instance.load(copy).skill_sources()
    assert sources["invoices"].source == "instance"
    assert sources["invoices"].folder.resolve() == invoices.resolve()
    assert sources["demo"].source == "engine"


def test_skill_typo_names_agent_and_skill(copy):
    add_skill(copy, "invoices")
    add_agent(copy, "fin@acme", {
        "role": "docs", "home": "~/f", "org": "acme", "skills": ["invoice"],
    })  # fmt: skip
    with pytest.raises(instance.InstanceError, match="fin@acme.*invoice"):
        instance.load(copy)


def test_a_retired_engine_skill_still_listed_is_dropped(copy):
    add_skill(copy, "invoices")
    add_agent(copy, "fin@acme", {
        "role": "docs", "home": "~/f", "org": "acme", "skills": ["learn", "invoices"],
    })  # fmt: skip
    assert instance.load(copy).agent("fin@acme")["skills"] == ["invoices"]


def test_an_instance_skill_with_a_retired_name_is_kept(copy):
    add_skill(copy, "learn")
    add_agent(copy, "fin@acme", {
        "role": "docs", "home": "~/f", "org": "acme", "skills": ["learn"],
    })  # fmt: skip
    assert instance.load(copy).agent("fin@acme")["skills"] == ["learn"]


def test_skill_shadowing_the_engine_needs_the_override(copy, engine_skill):
    add_skill(copy, "demo")
    with pytest.raises(instance.InstanceError, match="instance and engine.*skill:demo"):
        instance.load(copy)


def test_declared_skill_shadow_takes_the_instance(copy, engine_skill):
    mine = add_skill(copy, "demo")
    set_instance_keys(copy, overrides=["skill:demo"])
    sources = instance.load(copy).skill_sources()
    assert sources["demo"].source == "instance"
    assert sources["demo"].folder.resolve() == mine.resolve()


def test_skill_roots_are_the_instance_and_the_engine(copy):
    assert instance.load(copy).skill_roots() == [
        copy.resolve() / "skills",
        instance.ENGINE_HOME / "skills",
    ]


def test_lenient_load_without_broken_manifests_matches_strict(copy):
    strict = instance.load(copy)
    lenient = instance.load(copy, lenient=True)
    assert lenient is not strict
    assert lenient.roster == strict.roster
    assert lenient.dropped_agents == {}


# --[ the instructions budget ]--------------------------------------------------


def test_the_example_sets_no_instructions_budget():
    assert instance.load(EXAMPLE).instructions_max_bytes() is None


def test_an_instructions_budget_is_read_as_bytes():
    loaded = instance.load(EXAMPLE)
    loaded.data = {**loaded.data, "instructions": {"max_bytes": 16384}}
    assert loaded.instructions_max_bytes() == 16384


def test_an_absent_instructions_block_means_no_budget():
    loaded = instance.load(EXAMPLE)
    loaded.data = {k: v for k, v in loaded.data.items() if k != "instructions"}
    assert loaded.instructions_max_bytes() is None


@pytest.mark.parametrize(
    "block", [{"max_bytes": 0}, {"max_bytes": -1}, {"max_bytes": "16k"},
              {"max_bytes": True}, {"max_bytes": 1.5}, "16384"],
)  # fmt: skip
def test_a_bad_instructions_budget_is_refused(block):
    loaded = instance.load(EXAMPLE)
    loaded.data = {**loaded.data, "instructions": block}
    with pytest.raises(instance.InstanceError, match="instructions"):
        loaded.instructions_max_bytes()


def local_instance(copy, declared):
    path = copy / "instance.json"
    config = json.loads(path.read_text())
    config["local_mcp"] = declared
    path.write_text(json.dumps(config))
    return instance.Instance(copy)


def test_local_mcp_defaults_to_none_and_reads_the_operators_list(copy):
    assert instance.Instance(copy).local_mcp() == {}
    entry = {"by": "operator", "on": "2026-12-03", "gated": ["delete"]}
    assert local_instance(copy, {"memstore": entry}).local_mcp() == {"memstore": entry}


@pytest.mark.parametrize(
    "bad",
    [
        {"m": {"by": "agent", "on": "2026-12-03"}},
        {"m": {"by": "operator", "on": "soon"}},
        {"m": {"by": "operator", "on": "2026-12-03", "gated": "delete"}},
        {"m": {"by": "operator", "on": "2026-12-03", "gated": ["Del ete"]}},
        {"bad name": {"by": "operator", "on": "2026-12-03"}},
        ["m"],
    ],
)
def test_malformed_local_mcp_is_refused(copy, bad):
    with pytest.raises(instance.InstanceError, match="local_mcp"):
        local_instance(copy, bad)


# --[ the web search provider ]-------------------------------------------------


def test_web_search_is_off_by_default(copy):
    set_opencode(copy, None)
    assert instance.load(copy).opencode_websearch() is None


def test_a_named_web_search_provider_is_read(copy):
    set_opencode(copy, {"websearch": "exa"})
    assert instance.load(copy).opencode_websearch() == "exa"


@pytest.mark.parametrize("value", ["", 3, ["exa"]])
def test_a_bad_web_search_provider_is_refused(copy, value):
    set_opencode(copy, {"websearch": value})
    with pytest.raises(instance.InstanceError, match="websearch"):
        instance.load(copy)
