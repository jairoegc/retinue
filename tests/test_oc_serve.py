# ----------------------------------------------------------------------------
#  FILE     test_oc_serve.py
#  PURPOSE  Prove the operator's OpenCode server launcher builds the right
#           config, rules file, environment and command.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  READ     The only secret-shaped value here is the throwaway SENTINEL
#           below, fed through the ORCH_SERVE_PASSWORD test hook.
# ----------------------------------------------------------------------------
"""Tests for bin/oc_serve.py."""

import json
import os
import sys
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "bin"))

import oc_serve

SENTINEL = "unit-test-only"
PLUGIN = Path("/plugins/gate")
DEEPSEEK_BLOCK = {"npm": "@ai-sdk/openai-compatible", "models": {"chat": {}}}
DEFAULT_CLAUDE_BLOCK = {"models": {"haiku": {}, "sonnet": {}, "opus": {}}}


def roster_with(**opencode_blocks) -> dict:
    providers = {"subscription": {}}
    for name, block in opencode_blocks.items():
        providers[name] = {"opencode": block}
    return {"providers": providers}


def make_tree(tmp_path: Path) -> tuple[Path, Path]:
    parent = tmp_path / "agents"
    instance_root = parent / "orchestrator"
    instance_root.mkdir(parents=True)
    (parent / "CLAUDE.md").write_text("PARENT RULES\n")
    (instance_root / "CLAUDE.md").write_text("INSTANCE RULES\n")
    return instance_root, tmp_path / "accounts"


def snapshot_files(top: Path) -> dict:
    return {p: p.read_text() for p in top.rglob("*") if p.is_file()}


# --[ 1. build_config ]--------------------------------------------------------


def test_build_config_without_roster_blocks_has_only_default_provider():
    config = oc_serve.build_config({"providers": {}}, PLUGIN)
    assert config == {
        "$schema": "https://opencode.ai/config.json",
        "plugins": [str(PLUGIN)],
        "provider": {"claude-agent": DEFAULT_CLAUDE_BLOCK},
        "agent": {"title": {"disable": True}},
        "automations": False,
    }


def test_build_config_tolerates_roster_without_providers():
    config = oc_serve.build_config({}, PLUGIN)
    assert list(config["provider"]) == ["claude-agent"]


def test_build_config_keys_roster_block_by_opencode_provider_id():
    config = oc_serve.build_config(roster_with(deepseek=DEEPSEEK_BLOCK), PLUGIN)
    assert config["provider"]["deepseek"] == DEEPSEEK_BLOCK
    assert "claude-agent" in config["provider"]


def test_build_config_maps_subscription_block_to_claude_agent_and_roster_wins():
    block = {"models": {"sonnet": {"name": "mine"}}}
    config = oc_serve.build_config(roster_with(subscription=block), PLUGIN)
    assert config["provider"]["claude-agent"] == block
    assert "subscription" not in config["provider"]


def test_build_config_has_no_default_model():
    config = oc_serve.build_config(roster_with(deepseek=DEEPSEEK_BLOCK), PLUGIN)
    assert "model" not in config


def test_build_config_skips_providers_without_opencode_block():
    roster = {"providers": {"copilot": {}}}
    assert list(oc_serve.build_config(roster, PLUGIN)["provider"]) == ["claude-agent"]


def test_build_config_disables_the_title_agent():
    config = oc_serve.build_config({}, PLUGIN)
    assert config["agent"] == {"title": {"disable": True}}


# --[ 2. prepare_server ]------------------------------------------------------


def test_prepare_server_writes_opencode_json_with_plugins_and_providers(tmp_path):
    instance_root, root = make_tree(tmp_path)
    roster = roster_with(deepseek=DEEPSEEK_BLOCK)
    account, config_file = oc_serve.prepare_server(root, instance_root, roster, PLUGIN)
    assert account == root / "front-retinue"
    assert config_file == account / "config" / "opencode.json"
    assert json.loads(config_file.read_text()) == oc_serve.build_config(roster, PLUGIN)


def test_prepare_server_written_file_disables_the_title_agent(tmp_path):
    instance_root, root = make_tree(tmp_path)
    _, config_file = oc_serve.prepare_server(root, instance_root, {}, PLUGIN)
    assert json.loads(config_file.read_text())["agent"] == {"title": {"disable": True}}


def test_prepare_server_writes_nothing_outside_the_account_dir(tmp_path):
    instance_root, root = make_tree(tmp_path)
    before = set(tmp_path.rglob("*"))
    account, _ = oc_serve.prepare_server(root, instance_root, {}, PLUGIN)
    created = set(tmp_path.rglob("*")) - before
    for path in created:
        assert account in (path, *path.parents) or path == root


def test_prepare_server_writes_no_agents_md_in_the_instance_root(tmp_path):
    # The session hook assembles rules at runtime; a compiled file would
    # duplicate it and go stale.
    instance_root, root = make_tree(tmp_path)
    oc_serve.prepare_server(root, instance_root, {}, PLUGIN)
    assert not (instance_root / "AGENTS.md").exists()
    assert not (instance_root.parent / "AGENTS.md").exists()


def test_prepare_server_is_idempotent(tmp_path):
    instance_root, root = make_tree(tmp_path)
    first = oc_serve.prepare_server(root, instance_root, {}, PLUGIN)
    snapshot = snapshot_files(tmp_path)
    second = oc_serve.prepare_server(root, instance_root, {}, PLUGIN)
    assert first == second
    assert snapshot == snapshot_files(tmp_path)


def test_prepare_server_ignores_an_unflattenable_claude_md(tmp_path):
    instance_root, root = make_tree(tmp_path)
    (instance_root / "CLAUDE.md").write_text("@missing-import.md\n")
    _, config_file = oc_serve.prepare_server(root, instance_root, {}, PLUGIN)
    assert config_file.exists()
    assert not (instance_root / "AGENTS.md").exists()


# --[ 3. the outer box ]-------------------------------------------------------


def test_with_no_org_boxed_the_server_command_is_unchanged(tmp_path):
    env = {}

    assert oc_serve.box_server(["opencode"], [], tmp_path, env) == ["opencode"]
    assert env == {}


def test_a_boxed_org_wraps_the_server_and_sets_the_shell(tmp_path, monkeypatch):
    monkeypatch.setattr(oc_serve.sandbox, "available", lambda: None)
    env = {}

    command = oc_serve.box_server(["opencode"], ["acme"], tmp_path, env)

    assert command[0] == "bwrap" and command[-2:] == ["--", "opencode"]
    content = json.loads(env["OPENCODE_CONFIG_CONTENT"])
    assert content == {"shell": str(oc_serve.SESSION_SHELL)}
    assert env[oc_serve.product.env("SESSION_BOX")] == "1"
    assert os.access(oc_serve.SESSION_SHELL, os.X_OK)


def test_the_server_does_not_start_without_the_box_it_needs(tmp_path, monkeypatch):
    monkeypatch.setattr(oc_serve.sandbox, "available", lambda: "no bwrap")

    with pytest.raises(ValueError, match="no bwrap"):
        oc_serve.box_server(["opencode"], ["acme"], tmp_path, {})


def test_the_plugin_reads_the_same_box_variable():
    source = (
        Path(oc_serve.__file__).parent.parent / "opencode/session_box.ts"
    ).read_text()

    assert "_SESSION_BOX`" in source and oc_serve.product.env("SESSION_BOX").endswith(
        "_SESSION_BOX"
    )
