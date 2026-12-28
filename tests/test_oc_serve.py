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
import stat
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "bin"))

import oc_serve
from headless_opencode import opencode_env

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
    assert account == root / "server-retinue"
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


# --[ 3. server_env and server_command ]---------------------------------------


def test_server_env_adds_secret_only_as_opencode_server_password(tmp_path):
    account = tmp_path / "acc"
    config_file = account / "config" / "opencode.json"
    base = {"HOME": "/home/user", "PATH": "/bin", "INHERITED_SENTINEL": "leak"}
    env = oc_serve.server_env(account, config_file, SENTINEL, base)
    assert env["OPENCODE_SERVER_PASSWORD"] == SENTINEL
    assert "INHERITED_SENTINEL" not in env
    assert [k for k, v in env.items() if v == SENTINEL] == ["OPENCODE_SERVER_PASSWORD"]


def test_server_env_differs_from_opencode_env_by_the_secret_alone(tmp_path):
    account = tmp_path / "acc"
    config_file = account / "config" / "opencode.json"
    base = {"HOME": "/home/user", "PATH": "/bin"}
    env = oc_serve.server_env(account, config_file, SENTINEL, base)
    expected = {**opencode_env(account, config_file, base)}
    expected["OPENCODE_SERVER_PASSWORD"] = SENTINEL
    assert env == expected


def test_server_env_refuses_empty_password(tmp_path):
    with pytest.raises(ValueError):
        oc_serve.server_env(tmp_path, tmp_path / "c.json", "", {"HOME": "/h"})


def test_server_command_is_serve_with_hostname_and_port():
    assert oc_serve.server_command("/x/opencode", "192.0.2.3", 4096) == [
        "/x/opencode",
        "serve",
        "--hostname",
        "192.0.2.3",
        "--port",
        "4096",
    ]


# --[ 4. main ]-----------------------------------------------------------------


@pytest.fixture
def fake_instance(tmp_path, monkeypatch):
    instance_root, _ = make_tree(tmp_path)
    inst = SimpleNamespace(
        home=instance_root, roster=roster_with(), shared_config=lambda: (),
        opencode_bin=lambda: Path("/bin/opencode"),
    )  # fmt: skip
    monkeypatch.setattr(oc_serve.instance, "current_or_exit", lambda: inst)
    # The test process may itself be running inside a served session, where
    # the real variable is set: each test decides which one it exercises.
    monkeypatch.delenv(oc_serve.PASSWORD_ENV, raising=False)
    return inst


def write_fake_opencode(tmp_path: Path) -> tuple[Path, Path]:
    record = tmp_path / "record.json"
    script = tmp_path / "opencode"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "seen = {'argv': sys.argv, 'cwd': os.getcwd(), 'env': dict(os.environ)}\n"
        f"json.dump(seen, open({str(record)!r}, 'w'))\n"
        "sys.exit(7)\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script, record


def test_main_refuses_empty_password_and_starts_nothing(
    fake_instance, tmp_path, monkeypatch
):
    calls = []
    monkeypatch.setattr(oc_serve.subprocess, "call", lambda *a, **k: calls.append(a))
    monkeypatch.setenv("ORCH_SERVE_PASSWORD", "")
    monkeypatch.setattr(oc_serve.getpass, "getpass", lambda prompt="": "")
    argv = ["--hostname", "127.0.0.1", "--root", str(tmp_path / "r")]
    argv += ["--opencode-bin", "/bin/true"]
    assert oc_serve.main(argv) == 1
    assert calls == []


def test_main_runs_server_with_secret_in_env_not_argv(
    fake_instance, tmp_path, monkeypatch
):
    script, record = write_fake_opencode(tmp_path)
    monkeypatch.setenv("ORCH_SERVE_PASSWORD", SENTINEL)
    argv = ["--hostname", "127.0.0.1", "--port", "4999"]
    argv += ["--root", str(tmp_path / "r"), "--opencode-bin", str(script)]
    assert oc_serve.main(argv) == 7
    seen = json.loads(record.read_text())
    assert seen["argv"][1:] == ["serve", "--hostname", "127.0.0.1", "--port", "4999"]
    assert SENTINEL not in " ".join(seen["argv"])
    assert Path(seen["cwd"]).resolve() == fake_instance.home.resolve()
    assert seen["env"]["OPENCODE_SERVER_PASSWORD"] == SENTINEL


def test_main_takes_the_password_from_the_unit_environment(
    fake_instance, tmp_path, monkeypatch
):
    script, record = write_fake_opencode(tmp_path)
    monkeypatch.delenv("ORCH_SERVE_PASSWORD", raising=False)
    monkeypatch.setenv(oc_serve.PASSWORD_ENV, SENTINEL)
    monkeypatch.setattr(
        oc_serve.getpass, "getpass", lambda prompt="": pytest.fail("prompted")
    )
    argv = ["--hostname", "127.0.0.1", "--port", "4999"]
    argv += ["--root", str(tmp_path / "r"), "--opencode-bin", str(script)]
    assert oc_serve.main(argv) == 7
    seen = json.loads(record.read_text())
    assert SENTINEL not in " ".join(seen["argv"])
    assert seen["env"][oc_serve.PASSWORD_ENV] == SENTINEL


def test_main_prints_status_lines_without_the_secret(
    fake_instance, tmp_path, monkeypatch, capsys
):
    script, _ = write_fake_opencode(tmp_path)
    monkeypatch.setenv("ORCH_SERVE_PASSWORD", SENTINEL)
    argv = ["--hostname", "127.0.0.1", "--root", str(tmp_path / "r")]
    argv += ["--opencode-bin", str(script)]
    oc_serve.main(argv)
    captured = capsys.readouterr()
    assert SENTINEL not in captured.out + captured.err
    assert "http://127.0.0.1:4096" in captured.out
    assert "opencode" in captured.out


def test_main_exits_1_when_opencode_is_not_found(fake_instance, tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_SERVE_PASSWORD", SENTINEL)
    fake_instance.opencode_bin = lambda: None
    assert oc_serve.main(["--hostname", "127.0.0.1", "--root", str(tmp_path)]) == 1


def test_main_runs_the_instance_binary_when_the_flag_is_absent(
    fake_instance, tmp_path, monkeypatch
):
    script, record = write_fake_opencode(tmp_path)
    fake_instance.opencode_bin = lambda: script
    monkeypatch.setenv(oc_serve.PASSWORD_ENV, SENTINEL)
    argv = ["--hostname", "127.0.0.1", "--port", "4999", "--root", str(tmp_path / "r")]
    assert oc_serve.main(argv) == 7
    assert json.loads(record.read_text())["argv"][1] == "serve"


def test_the_flag_wins_over_the_instance_binary(fake_instance, tmp_path, monkeypatch):
    script, record = write_fake_opencode(tmp_path)
    other = tmp_path / "elsewhere"
    other.mkdir()
    monkeypatch.setenv(oc_serve.PASSWORD_ENV, SENTINEL)
    fake_instance.opencode_bin = lambda: other / "never-run"
    argv = ["--hostname", "127.0.0.1", "--root", str(tmp_path / "r")]
    argv += ["--opencode-bin", str(script)]
    assert oc_serve.main(argv) == 7
    assert record.exists()


def test_a_wrong_configured_binary_is_refused_with_its_path(
    fake_instance, tmp_path, monkeypatch
):
    def broken():
        raise oc_serve.instance.InstanceError("opencode.bin /gone is not executable")

    monkeypatch.setenv(oc_serve.PASSWORD_ENV, SENTINEL)
    fake_instance.opencode_bin = broken
    assert oc_serve.main(["--hostname", "127.0.0.1", "--root", str(tmp_path)]) == 1


def test_with_no_org_boxed_the_server_command_is_unchanged(tmp_path):
    config = tmp_path / "opencode.json"
    config.write_text("{}")

    assert oc_serve.box_server(config, ["opencode"], [], tmp_path) == ["opencode"]
    assert config.read_text() == "{}"


def test_a_boxed_org_wraps_the_server_and_sets_the_shell(tmp_path, monkeypatch):
    monkeypatch.setattr(oc_serve.sandbox, "available", lambda: None)
    config = tmp_path / "opencode.json"
    config.write_text("{}")

    command = oc_serve.box_server(config, ["opencode"], ["acme"], tmp_path)

    assert command[0] == "bwrap" and command[-2:] == ["--", "opencode"]
    assert json.loads(config.read_text())["shell"] == str(oc_serve.SESSION_SHELL)
    assert os.access(oc_serve.SESSION_SHELL, os.X_OK)


def test_the_server_does_not_start_without_the_box_it_needs(tmp_path, monkeypatch):
    monkeypatch.setattr(oc_serve.sandbox, "available", lambda: "no bwrap")

    with pytest.raises(ValueError, match="no bwrap"):
        oc_serve.box_server(tmp_path / "c.json", ["opencode"], ["acme"], tmp_path)


def test_the_plugin_reads_the_same_box_variable():
    source = (
        Path(oc_serve.__file__).parent.parent / "opencode/session_box.ts"
    ).read_text()

    assert "_SESSION_BOX`" in source and oc_serve.product.env("SESSION_BOX").endswith(
        "_SESSION_BOX"
    )
