# ----------------------------------------------------------------------------
#  FILE     test_front_opencode.py
#  PURPOSE  The front-end's OpenCode starts pinned, gated and boxed, or not.
#  PART OF  retinue
# ----------------------------------------------------------------------------
import json
from pathlib import Path

import front_opencode as front
import pytest
import test_session_shell as base

world = base.world
THEIRS = front.FRONT_END_PREFIXES[0]


def binary(folder: Path, says: str) -> Path:
    path = folder / "2.0.0/bin/opencode"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\necho opencode v{says}\n")
    path.chmod(0o755)
    return path


@pytest.fixture
def ready(world, monkeypatch):
    path = binary(world / "opt", "2.0.0")
    monkeypatch.setattr(front.instance, "require_opencode_bin", lambda _: path)
    gate = world / "plugin"
    gate.mkdir()
    monkeypatch.setattr(front, "DEFAULT_PLUGIN_DIR", gate)
    monkeypatch.setattr(front.session_shell, "boxed_orgs", lambda _: [])
    return world


def prepare(world, extra: dict | None = None):
    env = {"HOME": str(world / "home"), "PATH": "/bin", "OTHER": "no", **(extra or {})}
    return front.prepare(["serve", "--port", "0"], env, world / "accounts")


def test_arguments_and_the_front_ends_server_variables_pass_through(ready):
    content = {"plugins": ["-all"], "model": "x/y", "automations": True}

    command, env = prepare(
        ready, {THEIRS: "theirs", "OPENCODE_CONFIG_CONTENT": json.dumps(content)}
    )
    content = json.loads(env["OPENCODE_CONFIG_CONTENT"])

    assert command[1:] == ["serve", "--port", "0"]
    assert env[THEIRS] == "theirs"
    assert "OTHER" not in env
    assert content["model"] == "x/y"
    assert content["automations"] is False
    assert content["plugins"][0] == "-*"


def test_a_changed_version_is_refused_and_named(ready):
    binary(ready / "opt", "2.0.1")

    with pytest.raises(front.Refused, match=r"2\.0\.0.*2\.0\.1"):
        prepare(ready)


def test_a_missing_plugin_is_refused(ready, monkeypatch):
    monkeypatch.setattr(front, "DEFAULT_PLUGIN_DIR", ready / "gone")

    with pytest.raises(front.Refused, match="plugin missing"):
        prepare(ready)


def test_a_boxed_org_runs_the_server_in_the_outer_box(ready, monkeypatch):
    monkeypatch.setattr(front.session_shell, "boxed_orgs", lambda _: ["acme"])
    monkeypatch.setattr(front.oc_serve.sandbox, "available", lambda: None)

    command, env = prepare(ready)

    assert command[0].endswith("bwrap")
    assert command[-4].endswith("opencode")
    assert json.loads(env["OPENCODE_CONFIG_CONTENT"])["shell"].endswith(
        "session_shell.py"
    )
