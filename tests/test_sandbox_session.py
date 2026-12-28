# ----------------------------------------------------------------------------
#  FILE     test_sandbox_session.py
#  PURPOSE  The box of a session's shell command (session-org-sandbox).
#  PART OF  retinue
# ----------------------------------------------------------------------------
import subprocess

import pytest
import sandbox as s

needs_bwrap = pytest.mark.skipif(s.available() is not None, reason="no bwrap")

GIT = ["git", "-c", "user.email=t@example.com", "-c", "user.name=t"]


@pytest.fixture
def world(tmp_path):
    home = tmp_path.resolve()
    root = home / "repo"
    for folder in ("repo/a/app", "repo/a/lib", "repo/b/other", ".ssh", "state"):
        (home / folder).mkdir(parents=True)
    (root / "a/app/mine.txt").write_text("MINE")
    (root / "a/app/.env").write_text("TOPSECRET")
    (root / "a/app/.env.example").write_text("SAMPLE")
    (root / "a/lib/server.pem").write_text("PEMSECRET")
    (root / "b/other/theirs.txt").write_text("THEIRS")
    (home / ".ssh/config").write_text("LOGIN")
    (home / "state/records").write_text("STATE")
    (root / "a/app/link.txt").symlink_to(root / "b/other/theirs.txt")
    return home


def box(home, **kw):
    root = home / "repo"
    args = {
        "folder": root / "a/app",
        "org_folders": [root / "a"],
        "repo_root": root,
        "home": home,
        "hidden": [home / "state"],
        "secrets": s.secret_files([root / "a"]),
        # The test's home is under /tmp, which the box replaces; a real home
        # is visible through the root bind, so put these two back to hide them.
        "shared": [home / ".ssh", home / "state"],
    }
    return s.session_box(**{**args, **kw})


def run(home, script, **kw):
    argv = [*s.session_argv(box(home, **kw)), "bash", "-c", script]
    done = subprocess.run(argv, capture_output=True, text=True, check=False)
    return done.stdout + done.stderr


def test_secret_names_match_the_guard():
    hit = [".env", ".env.local", "id_rsa", "server.pem", "a.key", "c.pfx"]
    miss = [".env.example", ".envrc", "keys.py", "id_rsa.pub", "monkey"]
    assert [n for n in hit + miss if s.SECRET_FILE_RE.match(n)] == hit


@needs_bwrap
def test_the_own_org_is_readable_and_the_session_folder_writable(world):
    out = run(world, "cat mine.txt; echo x > new.txt && echo WROTE; ls ../lib")

    assert "MINE" in out and "WROTE" in out and "server.pem" in out


@needs_bwrap
def test_a_sibling_repo_is_read_only(world):
    assert "Read-only" in run(world, "echo x > ../lib/new.txt")


@needs_bwrap
@pytest.mark.parametrize(
    "script",
    [
        "cat ../../b/other/theirs.txt",
        "cat link.txt",
        "cat .en*",
        "grep -r SECRET ..",
        "cat ../lib/*.pem",
        "cat $FAKE_HOME/.ssh/config",
        "cat $FAKE_HOME/state/records",
    ],
)
def test_other_orgs_secrets_logins_and_state_stay_out(world, script, monkeypatch):
    monkeypatch.setenv("FAKE_HOME", str(world))
    out = run(world, script)

    for leaked in ("THEIRS", "TOPSECRET", "PEMSECRET", "LOGIN", "STATE"):
        assert leaked not in out


@needs_bwrap
def test_the_commands_folder_does_not_choose_the_org(world):
    out = run(world, "pwd; cat theirs.txt", cwd=world / "repo/b/other")

    assert str(world / "repo/a/app") in out and "THEIRS" not in out


@needs_bwrap
def test_an_approved_command_gets_logins_and_nothing_else(world):
    script = f"cat {world}/.ssh/config .env {world}/state/records"
    out = run(world, script, approved=True)

    assert "LOGIN" in out and "TOPSECRET" not in out and "STATE" not in out


def test_the_first_hidden_folder_stays_hidden_when_approved(world):
    store = world / s.HIDDEN_DIRS[0]

    assert store in box(world, approved=True).hidden_dirs


@needs_bwrap
def test_grants_and_shared_paths(world):
    theirs = world / "repo/b/other"
    out = run(
        world,
        f"cat {theirs}/theirs.txt; echo x > {theirs}/g && echo WROTE",
        grants=[theirs],
    )
    assert "THEIRS" in out and "WROTE" in out

    shared = theirs / "theirs.txt"
    assert "THEIRS" in run(world, f"cat {shared}", shared=[shared])
    assert "Read-only" in run(world, f"echo x > {shared}", shared=[shared])


@needs_bwrap
def test_another_orgs_folder_inside_ours_is_hidden(world):
    nested = world / "repo/a/lib"

    assert "server.pem" not in run(world, "ls ../lib", foreign=[nested])


@needs_bwrap
def test_commit_in_a_worktree(world):
    app = world / "repo/a/app"
    tree = world / "repo/a/app-task"
    for args in (
        ["init", "-q"],
        ["add", "mine.txt"],
        ["commit", "-qm", "init"],
        ["worktree", "add", "-q", "-b", "task", str(tree)],
    ):
        subprocess.run([*GIT, "-C", str(app), *args], check=True)

    script = " ".join(GIT) + " commit --allow-empty -qm work && echo DONE"
    out = run(world, script, folder=tree, git_dir=app / ".git")

    assert "DONE" in out


@pytest.mark.parametrize(
    "change",
    [
        {"folder": "repo"},
        {"folder": "repo/b/other"},
        {"git_dir": "repo/b/other"},
        {"grants": ["."]},
    ],
)
def test_a_box_that_would_leak_is_refused(world, change):
    kw = {
        k: [world / p for p in v] if isinstance(v, list) else world / v
        for k, v in change.items()
    }
    with pytest.raises(ValueError):
        box(world, **kw)


@needs_bwrap
def test_state_is_readable_when_nothing_hides_it(world):
    # Control: the "stays out" tests above are not passing vacuously.
    assert "STATE" in run(world, f"cat {world}/state/records", hidden=[])


@needs_bwrap
def test_a_repos_opencode_config_is_read_only(world):
    config = world / "repo/a/app/opencode.json"
    config.write_text("{}")

    out = run(world, "echo x > opencode.json || echo REFUSED")

    assert "REFUSED" in out and config.read_text() == "{}"


@needs_bwrap
def test_the_doors_out_of_the_box_are_shut(world):
    out = run(world, "ls -A /run /mnt; test -S /var/run/docker.sock && echo DOCKER")

    assert out.split() == ["/mnt:", "/run:"]


def test_name_resolution_survives_a_resolver_file_under_a_shut_folder(tmp_path):
    real = tmp_path / "shut/resolv.conf"
    real.parent.mkdir()
    real.write_text("nameserver 1.1.1.1")
    link = tmp_path / "resolv.conf"
    link.symlink_to(real)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(s, "ESCAPE_DIRS", (tmp_path / "shut",))
        argv = s.closed_doors(link)

    assert argv[-3:] == ["--ro-bind", str(real), str(real)]
