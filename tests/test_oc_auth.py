# ----------------------------------------------------------------------------
#  FILE     test_oc_auth.py
#  PURPOSE  Prove the OpenCode login wrapper builds the right invocation and
#           refuses to take a key on the command line.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  READ     main() runs as a real subprocess against a fake opencode script
#           so os.execve really happens. HOME is a tmp dir. SENTINEL is a
#           throwaway value, not a credential.
# ----------------------------------------------------------------------------
"""Tests for bin/oc_auth.py."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "bin"))

import oc_auth

SCRIPT = ENGINE / "bin" / "oc_auth.py"
SENTINEL = "unit-test-only"
DEEPSEEK_BLOCK = {"npm": "@ai-sdk/openai-compatible", "models": {"chat": {}}}

# --[ 1. build_invocation ]-----------------------------------------------------


def test_invocation_runs_opencode_with_the_args_and_a_private_server(tmp_path):
    argv, _ = oc_auth.build_invocation(
        ["auth", "login", "deepseek"], tmp_path / "acc", tmp_path / "c.json",
        "/bin/opencode", {"HOME": "/h"},
    )  # fmt: skip
    assert argv == ["/bin/opencode", "--standalone", "auth", "login", "deepseek"]


def test_an_explicit_server_is_left_alone():
    # The managed service takes one fixed port whatever the account, so a
    # second account's login would collide with the first. --standalone is
    # the fix; a server the operator names is theirs to keep.
    assert oc_auth.private_server(["auth", "list"]) == ["--standalone", "auth", "list"]
    for named in (["--standalone", "auth", "list"], ["--server", "http://x", "auth"]):
        assert oc_auth.private_server(named) == named


def test_env_points_at_the_account_and_config(tmp_path):
    account = tmp_path / "acc"
    _, env = oc_auth.build_invocation(
        ["auth", "list"], account, tmp_path / "c.json", "oc", {"HOME": "/h"}
    )
    assert env["XDG_DATA_HOME"] == str(account / "data")
    assert env["XDG_CONFIG_HOME"] == str(account / "config")
    assert env["OPENCODE_CONFIG"] == str(tmp_path / "c.json")


def test_env_has_no_server_password_and_inherits_nothing_else(tmp_path):
    base = {
        "HOME": "/h",
        "PATH": "/p",
        "OPENCODE_SERVER_PASSWORD": SENTINEL,
        "SENTINEL_VAR": SENTINEL,
    }
    _, env = oc_auth.build_invocation(
        ["auth", "list"], tmp_path, tmp_path / "c", "oc", base
    )
    assert "OPENCODE_SERVER_PASSWORD" not in env
    assert SENTINEL not in env.values()


# --[ 2. main, as a subprocess ]------------------------------------------------


def _sandbox(tmp_path: Path, *, with_opencode=True) -> dict:
    home = tmp_path / "home"
    (home / ".config/retinue").mkdir(parents=True)
    record = tmp_path / "record.json"
    fake = tmp_path / "bin" / "opencode"
    fake.parent.mkdir()
    if with_opencode:
        fake.write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, sys\n"
            f"json.dump({{'argv': sys.argv[1:], 'env': dict(os.environ),"
            f" 'stdin_tty': sys.stdin.isatty()}}, open({str(record)!r}, 'w'))\n"
        )
        fake.chmod(0o755)
    inst = tmp_path / "inst"
    shutil.copytree(ENGINE / "instance.example", inst)
    roster = json.loads((inst / "roster.json").read_text())
    roster.setdefault("providers", {})["deepseek"] = {"opencode": DEEPSEEK_BLOCK}
    (inst / "roster.json").write_text(json.dumps(roster))
    (home / ".config/retinue/instance").symlink_to(inst)
    return {"home": home, "record": record, "fake": fake, "root": tmp_path / "accounts",
            "inst": inst}  # fmt: skip


def name_binary_in_the_instance(box: dict, value) -> None:
    path = box["inst"] / "instance.json"
    data = json.loads(path.read_text())
    data["opencode"] = {"bin": value}
    path.write_text(json.dumps(data))


def _run(box: dict, *args: str, with_flag=True, extra_env: dict | None = None):
    env = {"HOME": str(box["home"]), "PATH": os.environ["PATH"], **(extra_env or {})}
    command = [sys.executable, str(SCRIPT), "--root", str(box["root"])]
    if with_flag:
        command += ["--opencode-bin", str(box["fake"])]
    return subprocess.run(
        [*command, *args],
        env=env, capture_output=True, text=True, check=False, timeout=30,
    )  # fmt: skip


def test_login_execs_opencode_with_args_and_prepares_the_provider(tmp_path):
    box = _sandbox(tmp_path)
    proc = _run(box, "auth", "login", "deepseek",
                extra_env={"OPENCODE_SERVER_PASSWORD": SENTINEL})  # fmt: skip
    assert proc.returncode == 0, proc.stderr
    seen = json.loads(box["record"].read_text())
    assert seen["argv"] == ["--standalone", "auth", "login", "deepseek"]
    account = box["root"] / "server-retinue"
    assert seen["env"]["XDG_DATA_HOME"] == str(account / "data")
    assert "OPENCODE_SERVER_PASSWORD" not in seen["env"]
    config = json.loads(Path(seen["env"]["OPENCODE_CONFIG"]).read_text())
    assert config["provider"]["deepseek"] == DEEPSEEK_BLOCK


def test_login_names_the_login_store_on_stderr(tmp_path):
    box = _sandbox(tmp_path)
    proc = _run(box, "auth", "login", "deepseek")
    store = box["root"] / "server-retinue" / "data" / "opencode" / "opencode.db"
    assert str(store) in proc.stderr


def test_answer_flag_is_refused_and_opencode_never_runs(tmp_path):
    box = _sandbox(tmp_path)
    for bad in (["--answer", "k"], ["--answer=k"]):
        proc = _run(box, "auth", "login", "deepseek", *bad)
        assert proc.returncode == 2
        assert "--answer" in proc.stderr
    assert not box["record"].exists()


def test_no_args_is_refused(tmp_path):
    box = _sandbox(tmp_path)
    proc = _run(box)
    assert proc.returncode == 2
    assert not box["record"].exists()


def test_missing_opencode_exits_1(tmp_path):
    box = _sandbox(tmp_path, with_opencode=False)
    proc = _run(box, "auth", "list")
    assert proc.returncode == 1
    assert "opencode" in proc.stderr


def test_without_the_flag_the_instance_binary_runs(tmp_path):
    box = _sandbox(tmp_path)
    name_binary_in_the_instance(box, str(box["fake"]))
    proc = _run(box, "auth", "login", "deepseek", with_flag=False)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(box["record"].read_text())["argv"] == [
        "--standalone",
        "auth",
        "login",
        "deepseek",
    ]


def test_nothing_resolving_exits_1_naming_both_fixes(tmp_path):
    box = _sandbox(tmp_path, with_opencode=False)
    name_binary_in_the_instance(box, None)
    empty = tmp_path / "empty-path"
    empty.mkdir()
    proc = _run(box, "auth", "list", with_flag=False,
                extra_env={"PATH": str(empty)})  # fmt: skip
    assert proc.returncode == 1
    assert "opencode.bin" in proc.stderr and "PATH" in proc.stderr


# --[ 3. delegation accounts ]--------------------------------------------------


def test_account_orgs_default_to_every_org_listing_the_provider():
    roster = {"org_providers": {"acme": ["deepseek"], "work": ["copilot"],
                                "home": ["local", "deepseek"]}}  # fmt: skip
    assert oc_auth.account_orgs(roster, "deepseek", []) == ["acme", "home"]
    assert oc_auth.account_orgs(roster, "deepseek", ["work", "work"]) == ["work"]


def test_default_args_log_in_to_the_opencode_id():
    assert oc_auth.default_args("deepseek")[:2] == ["auth", "login"]


def _with_orgs(box: dict, orgs: dict) -> None:
    path = box["inst"] / "roster.json"
    roster = json.loads(path.read_text())
    roster["org_providers"] = orgs
    path.write_text(json.dumps(roster))


def test_one_account_execs_opencode_in_that_account(tmp_path):
    box = _sandbox(tmp_path)
    proc = _run(box, "--account", "deepseek", "--org", "acme")
    assert proc.returncode == 0, proc.stderr
    seen = json.loads(box["record"].read_text())
    account = box["root"] / "deepseek-acme"
    assert seen["argv"][1:3] == ["auth", "login"]
    assert seen["env"]["XDG_DATA_HOME"] == str(account / "data")
    config = json.loads(Path(seen["env"]["OPENCODE_CONFIG"]).read_text())
    assert config["provider"]["deepseek"] == DEEPSEEK_BLOCK
    assert not (box["root"] / "server-retinue").exists()


def test_every_listing_org_gets_its_own_login(tmp_path):
    box = _sandbox(tmp_path)
    _with_orgs(box, {"acme": ["deepseek"], "beta": ["deepseek"], "work": ["copilot"]})
    proc = _run(box, "--account", "deepseek")
    assert proc.returncode == 0, proc.stderr
    assert "[1/2] login store: deepseek-acme" in proc.stderr
    assert "[2/2] login store: deepseek-beta" in proc.stderr
    assert not (box["root"] / "deepseek-work").exists()


def test_no_org_listing_the_provider_is_refused(tmp_path):
    box = _sandbox(tmp_path)
    _with_orgs(box, {"acme": ["local"]})
    proc = _run(box, "--account", "deepseek")
    assert proc.returncode == 2
    assert not box["record"].exists()


def test_org_without_account_is_refused(tmp_path):
    box = _sandbox(tmp_path)
    proc = _run(box, "--org", "acme", "auth", "list")
    assert proc.returncode == 2
    assert not box["record"].exists()


def test_unsafe_org_is_refused(tmp_path):
    box = _sandbox(tmp_path)
    proc = _run(box, "--account", "deepseek", "--org", "../x")
    assert proc.returncode == 2
    assert not box["record"].exists()


def test_a_wrong_configured_binary_is_refused_with_its_path(tmp_path):
    box = _sandbox(tmp_path, with_opencode=False)
    name_binary_in_the_instance(box, str(tmp_path / "gone"))
    proc = _run(box, "auth", "list", with_flag=False)
    assert proc.returncode == 1
    assert "gone" in proc.stderr
    assert not box["record"].exists()
