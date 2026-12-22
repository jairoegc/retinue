# gate_pin.py (gate-standalone 1.2): the engine pins a gate version and
# doctor reports a mismatch. Real git in temp dirs.

import json
import subprocess
from pathlib import Path

import gate_pin
import pytest

ENV = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@localhost",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@localhost",
    "HOME": "/nonexistent",
    "PATH": "/usr/bin:/bin",
}


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, env=ENV, check=True, capture_output=True, text=True
    ).stdout.strip()


def repo_with(folder: Path, files: dict) -> None:
    folder.mkdir(parents=True)
    git(folder, "init", "-q", "-b", "main")
    for rel, text in files.items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(text)
    git(folder, "add", "-A")
    git(folder, "commit", "-qm", "x")


@pytest.fixture
def pair(tmp_path):
    engine, checkout = tmp_path / "engine", tmp_path / "retinue-gate"
    shared = {"gate/common.py": "c\n", "gate/opencode/plugin.ts": "p\n"}
    repo_with(engine, {"bin/x.py": ""})  # the engine carries no gate (4.4)
    repo_with(checkout, {**shared, "README.md": "r\n"})
    git(checkout, "tag", "-a", "v0.1.0", "-m", "v")
    return engine, checkout


def test_set_pins_the_tagged_head_and_show_is_clean(pair):
    engine, checkout = pair
    pin = gate_pin.set_pin(engine, environ={})
    assert pin == {"version": "0.1.0", "commit": git(checkout, "rev-parse", "HEAD")}
    assert json.loads((engine / "gate.pin.json").read_text()) == pin
    answers = gate_pin.compare(engine, environ={})
    assert all(ok for ok, _ in answers), answers


def test_an_untagged_head_is_not_pinned(pair):
    engine, checkout = pair
    (checkout / "gate/common.py").write_text("c2\n")
    git(checkout, "commit", "-qam", "y")
    with pytest.raises(RuntimeError, match="no v<version> tag"):
        gate_pin.set_pin(engine, environ={})


def test_a_moved_checkout_is_a_mismatch(pair):
    engine, checkout = pair
    gate_pin.set_pin(engine, environ={})
    (checkout / "gate/common.py").write_text("c2\n")
    git(checkout, "commit", "-qam", "y")
    (head,) = gate_pin.compare(engine, environ={})
    assert not head[0] and "the engine pins 0.1.0" in head[1]


def test_uncommitted_changes_in_the_checkout_warn_with_a_fix(pair):
    engine, checkout = pair
    gate_pin.set_pin(engine, environ={})
    (checkout / "gate/common.py").write_text("half done\n")
    (checkout / "gate/new.py").write_text("")
    head, dirty = gate_pin.compare(engine, environ={})
    assert head[0]  # HEAD is still the pin
    ok, line, fix = dirty
    assert not ok and "2 uncommitted change(s)" in line
    assert str(checkout) in fix and "worktree" in fix


def test_no_checkout_or_no_pin_answers_once(pair, tmp_path):
    engine, _ = pair
    assert not gate_pin.compare(engine, environ={})[0][0]
    gate_pin.set_pin(engine, environ={})
    (answer,) = gate_pin.compare(
        engine, environ={gate_pin.GATE_DIR_ENV: str(tmp_path / "none")}
    )
    assert not answer[0] and "no gate checkout" in answer[1]


def test_this_engines_pin_is_well_formed():
    pin = gate_pin.read_pin()
    assert pin is not None and len(pin["commit"]) == 40


def test_the_live_gate_is_the_gates_own_never_an_engine_copy(pair, tmp_path):
    engine, checkout = pair
    assert gate_pin.live_gate_dir(environ={}, engine_dir=engine) == checkout / "gate"
    missing = {gate_pin.GATE_DIR_ENV: str(tmp_path / "none")}
    assert gate_pin.live_gate_dir(environ=missing, engine_dir=engine) == (
        tmp_path / "none/gate"
    )


def install_of(repo: Path, dest: Path) -> Path:
    """A `git archive` copy of HEAD: the tree, no .git (engine-release-install)."""
    dest.mkdir(parents=True)
    tar = subprocess.run(
        ["git", "archive", "HEAD"], cwd=repo, env=ENV, check=True, capture_output=True
    ).stdout
    subprocess.run(["tar", "-x", "-C", str(dest)], input=tar, check=True)
    return dest


def test_an_installed_gate_at_the_pin_is_clean(pair, tmp_path):
    engine, checkout = pair
    (checkout / "VERSION").write_text("0.1.0\n")
    git(checkout, "add", "-A")
    git(checkout, "commit", "-qm", "v")
    git(checkout, "tag", "-f", "-a", "v0.1.0", "-m", "v")
    gate_pin.set_pin(engine, environ={})
    install = install_of(checkout, tmp_path / "opt/gate/0.1.0")
    env = {gate_pin.GATE_DIR_ENV: str(install)}
    (head,) = gate_pin.compare(engine, environ=env)
    assert head == (True, f"gate install at the pin (0.1.0) in {install}")
    # An installed engine (no .git) reads its own files the same way.
    copy = install_of(engine, tmp_path / "opt/engine/0.1.0")
    (copy / "gate.pin.json").write_text((engine / "gate.pin.json").read_text())
    assert all(a[0] for a in gate_pin.compare(copy, environ=env))


def test_an_installed_gate_off_the_pin_or_changed_is_a_mismatch(pair, tmp_path):
    engine, checkout = pair
    gate_pin.set_pin(engine, environ={})
    install = install_of(checkout, tmp_path / "opt/gate/x")
    (install / "VERSION").write_text("0.2.0\n")
    (install / "gate/common.py").write_text("other\n")
    (head,) = gate_pin.compare(engine, environ={gate_pin.GATE_DIR_ENV: str(install)})
    assert not head[0] and "gate install at 0.2.0" in head[1]
    assert "the engine pins 0.1.0" in head[1]


def test_require_gate_puts_the_gate_on_the_path_or_fails(pair, tmp_path, monkeypatch):
    engine, checkout = pair
    monkeypatch.setattr(gate_pin.sys, "path", [])
    assert gate_pin.require_gate(environ={}, engine_dir=engine) == checkout / "gate"
    assert gate_pin.sys.path == [str(checkout / "gate")]
    missing = {gate_pin.GATE_DIR_ENV: str(tmp_path / "none")}
    with pytest.raises(gate_pin.GateMissing, match="adopt one"):
        gate_pin.require_gate(environ=missing, engine_dir=engine)


def test_gate_dir_order_env_then_release_then_beside_the_engine(tmp_path):
    engine = tmp_path / "agents/retinue"
    rel = tmp_path / "release.json"
    beside = tmp_path / "agents/retinue-gate"
    assert gate_pin.gate_dir({}, engine, release_file=rel) == beside
    gate = {"version": "0.3.4", "commit": "c" * 40}
    rel.write_text(
        json.dumps({"opt": str(tmp_path / "opt"), "products": {"gate": gate}})
    )
    assert (
        gate_pin.gate_dir({}, engine, release_file=rel) == tmp_path / "opt/gate/current"
    )
    rel.write_text(
        json.dumps({"products": {"gate": {**gate, "dev": str(tmp_path / "src")}}})
    )
    assert gate_pin.gate_dir({}, engine, release_file=rel) == tmp_path / "src"
    env = {gate_pin.GATE_DIR_ENV: str(tmp_path / "env")}
    assert gate_pin.gate_dir(env, engine, release_file=rel) == tmp_path / "env"
    rel.write_text("{")  # malformed: falls back, the doctor reports it
    assert gate_pin.gate_dir({}, engine, release_file=rel) == beside
