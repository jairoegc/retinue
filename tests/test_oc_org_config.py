# ----------------------------------------------------------------------------
#  FILE     test_oc_org_config.py
#  PURPOSE  The org root's OpenCode config and rules mirror.
#  PART OF  retinue
# ----------------------------------------------------------------------------
"""Tests for bin/oc_org_config.py."""


def test_org_config_merges_skills_and_keeps_the_mcp_block(tmp_path):
    import json

    import oc_org_config

    path = tmp_path / "opencode.json"
    path.write_text(json.dumps({"mcp": {"servers": {"atlassian": {"type": "remote"}}}}))
    _, changed = oc_org_config.ensure(tmp_path)
    assert changed is True
    data = json.loads(path.read_text())
    assert data["skills"] == [".claude/skills"]
    assert "atlassian" in data["mcp"]["servers"]


def test_org_config_is_idempotent(tmp_path):
    import oc_org_config

    oc_org_config.ensure(tmp_path)
    path, changed = oc_org_config.ensure(tmp_path)
    assert changed is False
    assert oc_org_config.has_skills(path) is True


def test_org_config_prefers_an_existing_jsonc(tmp_path):
    import oc_org_config

    (tmp_path / "opencode.jsonc").write_text("{}")
    assert oc_org_config.config_path(tmp_path).name == "opencode.jsonc"


def test_org_config_leaves_unparsable_text_alone(tmp_path):
    import oc_org_config

    path = tmp_path / "opencode.json"
    path.write_text("{not json")
    _, changed = oc_org_config.ensure(tmp_path)
    assert changed is False
    assert path.read_text() == "{not json"


def test_org_roots_lists_each_org_once(tmp_path):
    import oc_org_config

    root = tmp_path / "repo"
    roster = {"agents": {
        "a@one": {"home": str(root / "one/a")},
        "b@one": {"home": str(root / "one/b")},
        "c@two": {"home": str(root / "two/c")},
    }}  # fmt: skip
    (root / "one/a").mkdir(parents=True)
    (root / "one/b").mkdir(parents=True)
    (root / "two/c").mkdir(parents=True)
    assert [p.name for p in oc_org_config.org_roots(roster, root)] == ["one", "two"]


def test_org_mirror_written_when_missing_and_left_when_hand_written(tmp_path):
    import agents_md
    import oc_org_config

    assert oc_org_config.mirror_state(tmp_path) == "none"
    (tmp_path / "CLAUDE.md").write_text("# Org rules\n")
    assert oc_org_config.mirror_state(tmp_path) == "missing"
    _, changed = oc_org_config.ensure_mirror(tmp_path)
    assert changed is True
    text = (tmp_path / "AGENTS.md").read_text()
    assert agents_md.is_generated_mirror(text) and "# Org rules" in text
    assert oc_org_config.ensure_mirror(tmp_path)[1] is False

    (tmp_path / "CLAUDE.md").write_text("# Org rules v2\n")
    assert oc_org_config.mirror_state(tmp_path) == "stale"
    assert oc_org_config.ensure_mirror(tmp_path)[1] is True

    (tmp_path / "AGENTS.md").write_text("# mine\n")
    assert oc_org_config.mirror_state(tmp_path) == "hand-written"
    assert oc_org_config.ensure_mirror(tmp_path)[1] is False
    assert (tmp_path / "AGENTS.md").read_text() == "# mine\n"
