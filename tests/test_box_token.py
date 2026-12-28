# ----------------------------------------------------------------------------
#  FILE     test_box_token.py
#  PURPOSE  A boxed org reads GitHub with its own token, and the doctor says so.
#  PART OF  retinue
# ----------------------------------------------------------------------------
import os
import subprocess

import box_token
import doctor
import pytest
import session_shell as shell
import test_session_shell as base
from doctor_checks import session_box
from test_session_shell import SID, needs_bwrap, record

world = base.world


@pytest.fixture
def tokens(world, monkeypatch):
    monkeypatch.setattr(box_token, "token_dir", lambda: world / "tokens")
    box_token.save("acme", "read-only-acme")
    box_token.save("personal", "read-only-personal")
    return world / "tokens"


def fill(env: dict) -> str:
    """What git would send to GitHub."""
    done = subprocess.run(
        ["git", "credential", "fill"],
        input="protocol=https\nhost=github.com\n\n",
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return done.stdout + done.stderr


def test_the_token_is_private_and_never_an_argument(tokens):
    path = box_token.token_path("acme")
    env = box_token.git_env(path)

    assert path.stat().st_mode & 0o777 == 0o600
    assert env["GH_TOKEN"] == "read-only-acme"
    assert not any("read-only-acme" in v for k, v in env.items() if k != "GH_TOKEN")


def test_git_answers_with_the_token_over_a_stored_login(tokens, tmp_path):
    stored = tmp_path / "stored"
    stored.write_text("https://me:FULL-LOGIN@github.com\n")
    config = tmp_path / "gitconfig"
    config.write_text(f"[credential]\n helper = store --file={stored}\n")
    # A boxed session's own token would otherwise be inherited.
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("GIT_CONFIG") and k != "GH_TOKEN"
    }
    env["GIT_CONFIG_GLOBAL"] = str(config)

    assert "FULL-LOGIN" in fill(env)
    out = fill({**env, **box_token.git_env(box_token.token_path("acme"))})
    assert "password=read-only-acme" in out and "FULL-LOGIN" not in out


@needs_bwrap
def test_a_box_sees_its_own_token_and_no_other(world, tokens):
    record(world, "repos/acme/planning")
    env: dict = {}
    script = f"cat {tokens}/acme; cat {tokens}/personal"

    argv = shell.command(["-c", script], SID, world / "repos", env)
    done = subprocess.run(argv, capture_output=True, text=True, check=False)

    assert env["GH_TOKEN"] == "read-only-acme"
    assert "read-only-acme" in done.stdout
    assert "read-only-personal" not in done.stdout


def test_the_doctor_says_off_when_no_org_is_boxed(world):
    loaded = shell.instance.current()
    loaded.data["services"]["gate"]["session_sandbox"] = []
    ctx = doctor.make_context(loaded.home)
    ctx.loaded = loaded

    assert [r.evidence[:3] for r in session_box.check_session_box(ctx)] == ["off"]


@needs_bwrap
def test_the_doctor_canary_holds_for_a_boxed_org(world):
    assert session_box.canary(shell.instance.current(), "acme") is None
