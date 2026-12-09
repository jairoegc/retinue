# ----------------------------------------------------------------------------
#  FILE     test_sandbox.py
#  PURPOSE  The bwrap prefix of a headless run (headless-run-sandbox).
#  PART OF  retinue
# ----------------------------------------------------------------------------
import shutil
import subprocess

import gate_policy
import pytest
import sandbox as s


@pytest.fixture
def home(tmp_path):
    for d in (".secrets", ".ssh", ".t3", "acc/claude-acme", "repo/x", "state"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / ".git-credentials").write_text("https://u:p@example.org\n")
    return tmp_path


def mounts(home, *writable, reopen=True):
    dirs, files = s.hidden_paths(home, home / "acc")
    return s.Mounts(
        writable=tuple(writable),
        hidden_dirs=dirs,
        hidden_files=files,
        reopen=(home / "acc",) if reopen else (),
    )


def pairs(argv, flag):
    return [argv[i + 1] for i, a in enumerate(argv) if a == flag]


def test_root_is_read_only_and_tmp_private(home):
    argv = s.sandbox_argv(mounts(home, home / "repo/x"))
    assert argv[:4] == ["bwrap", "--ro-bind", "/", "/"]
    assert "/tmp" in pairs(argv, "--tmpfs")
    assert argv[-1] == "--"


def test_credentials_front_end_and_accounts_are_hidden(home):
    argv = s.sandbox_argv(mounts(home, home / "repo/x"))
    hidden = pairs(argv, "--tmpfs")
    for d in (".secrets", ".ssh", ".t3", "acc"):
        assert str(home / d) in hidden
    assert argv[argv.index(str(home / ".git-credentials")) - 1] == "/dev/null"


def test_hidden_list_follows_the_gate_policy_front_end_stores(home):
    dirs, _ = s.hidden_paths(home, home / "acc")
    for folder in gate_policy.FRONT_END_STORES.values():
        assert home / folder in dirs


def test_missing_hidden_paths_are_skipped(tmp_path):
    (tmp_path / "w").mkdir()
    argv = s.sandbox_argv(mounts(tmp_path, tmp_path / "w"))
    assert str(tmp_path / ".ssh") not in argv
    assert str(tmp_path / ".git-credentials") not in argv


def test_writable_binds_come_after_the_hides(home):
    argv = s.sandbox_argv(mounts(home, home / "repo/x", home / "acc/claude-acme"))
    last_hide = max(i for i, a in enumerate(argv) if a == "--tmpfs")
    first_bind = argv.index("--bind")
    assert first_bind > last_hide
    assert pairs(argv, "--bind") == [
        str(home / "repo/x"),
        str(home / "acc/claude-acme"),
    ]


def test_a_writable_folder_cannot_expose_a_hidden_one(home):
    with pytest.raises(ValueError, match="expose"):
        s.sandbox_argv(mounts(home, home))
    with pytest.raises(ValueError, match="expose"):
        s.sandbox_argv(mounts(home, home / ".ssh"))


def test_only_the_reopened_root_may_hold_a_writable_bind(home):
    with pytest.raises(ValueError, match="expose"):
        s.sandbox_argv(mounts(home, home / "acc/claude-acme", reopen=False))


def test_missing_writable_folder_is_refused(home):
    with pytest.raises(ValueError, match="does not exist"):
        s.sandbox_argv(mounts(home, home / "nope"))


def test_duplicates_are_bound_once(home):
    argv = s.sandbox_argv(mounts(home, home / "repo/x", home / "repo/x"))
    assert pairs(argv, "--bind") == [str(home / "repo/x")]


def test_available_reports_a_missing_bwrap(monkeypatch):
    s.available.cache_clear()
    monkeypatch.setattr(s.shutil, "which", lambda _: None)
    assert s.available() == "bwrap is not on the PATH"
    s.available.cache_clear()


@pytest.mark.skipif(shutil.which("bwrap") is None, reason="no bwrap")
def test_a_rewritten_push_lands_nothing(tmp_path):
    remote, work = tmp_path / "remote.git", tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    work.mkdir()
    git = ["git", "-C", str(work), "-c", "user.name=t", "-c", "user.email=t@e"]
    subprocess.run([*git, "init", "-q", "-b", "main"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "i"], check=True)
    subprocess.run([*git, "remote", "add", "origin", str(remote)], check=True)
    s.available.cache_clear()
    if s.available():
        pytest.skip(s.available())
    prefix = s.sandbox_argv(s.Mounts((work,), (), ()))
    cmd = 'eval "git push origin HEAD:x"; echo ok > note.txt'
    subprocess.run(
        [*prefix, "bash", "-c", cmd], cwd=work, capture_output=True, check=False
    )
    branches = subprocess.run(
        ["git", "-C", str(remote), "branch"], capture_output=True, text=True, check=True
    ).stdout
    assert branches.strip() == ""
    assert (work / "note.txt").read_text() == "ok\n"


# --[ run_opencode and delegate wiring ]--------------------------------------

from headless_opencode import SUBTYPE_SANDBOX_UNAVAILABLE, run_opencode
from opencode_gate import Verdict
from test_headless_opencode import _account, _fake_opencode, _spec, _text


def test_an_unavailable_sandbox_never_runs_the_gate_or_the_model(tmp_path):
    fake, record, _ = _fake_opencode(tmp_path, [_text("x")])
    account, config = _account(tmp_path)
    called = []

    result = run_opencode(
        _spec(tmp_path), "p/m", account, config, str(fake), None,
        gate_check=lambda *a, **k: called.append(a) or Verdict(True, "live"),
        mounts=s.Mounts((tmp_path,), (), ()),
        sandbox_check=lambda: "bwrap is not on the PATH",
    )  # fmt: skip

    assert (result.ok, result.subtype) == (False, SUBTYPE_SANDBOX_UNAVAILABLE)
    assert result.text == "bwrap is not on the PATH"
    assert not called and not record.exists()


def test_a_mount_error_is_sandbox_unavailable(tmp_path):
    fake, record, _ = _fake_opencode(tmp_path, [_text("x")])
    account, config = _account(tmp_path)
    result = run_opencode(
        _spec(tmp_path), "p/m", account, config, str(fake), None,
        gate_check=lambda *a, **k: Verdict(True, "live"),
        mounts=s.Mounts((tmp_path / "missing",), (), ()),
        sandbox_check=lambda: None,
    )  # fmt: skip
    assert result.subtype == SUBTYPE_SANDBOX_UNAVAILABLE
    assert not record.exists()


@pytest.mark.skipif(shutil.which("bwrap") is None, reason="no bwrap")
def test_the_run_and_its_canary_start_inside_the_sandbox(tmp_path):
    import json

    s.available.cache_clear()
    if s.available():
        pytest.skip(s.available())
    fake, record, _ = _fake_opencode(tmp_path, [_text("hi", "ses_1")])
    account, config = _account(tmp_path)
    wraps = []

    def gate(opencode_bin, plugin_dir, wrap=None):
        wraps.append(wrap(tmp_path / "world") if wrap else None)
        return Verdict(True, "live")

    (tmp_path / "world").mkdir()
    result = run_opencode(
        _spec(tmp_path), "p/m", account, config, str(fake), None,
        gate_check=gate, mounts=s.Mounts((tmp_path,), (), ()),
    )  # fmt: skip

    assert (result.ok, result.text) == (True, "hi")
    seen = json.loads(record.read_text())
    assert seen["env"]["GIT_TERMINAL_PROMPT"] == "0"
    assert wraps[0][0] == "bwrap" and str(tmp_path / "world") in wraps[0]


class _Loaded:
    def __init__(self, on, login):
        self.on, self.login = on, login

    def service(self, name):
        return {"headless_sandbox": True} if self.on else {}

    def org_of(self, cwd):
        return "acme"

    def claude_config_dir(self, org):
        return self.login


def test_run_mounts_follow_the_switch_and_the_provider(tmp_path):
    import delegate

    login = tmp_path / "claude-acme"
    login.mkdir()
    spec = _spec(tmp_path)
    assert (
        delegate.run_mounts("deepseek", tmp_path, spec, _Loaded(False, login)) is None
    )
    plain = delegate.run_mounts(
        "deepseek", tmp_path, spec, _Loaded(True, login), tmp_path
    )
    claude = delegate.run_mounts(
        "claude-agent", tmp_path, spec, _Loaded(True, login), tmp_path
    )
    assert login not in plain.writable
    assert login in claude.writable
    assert tmp_path / ".ssh" in plain.hidden_dirs
    assert delegate.ACCOUNTS_ROOT in plain.reopen
