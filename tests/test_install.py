# install.py (engine-release-install D1, 2.1): a tag becomes a read-only
# copy under <opt>/<product>/<version>. Real git in temp dirs.

import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import install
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
NOW = datetime(2026, 12, 17, tzinfo=timezone.utc)


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, env=ENV, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def source(tmp_path):
    repo = tmp_path / "retinue-gate"
    (repo / "gate").mkdir(parents=True)
    (repo / "gate/common.py").write_text("c\n")
    (repo / "VERSION").write_text("0.1.0\n")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "x")
    git(repo, "tag", "-a", "v0.1.0", "-m", "v")
    (repo / "gate/common.py").write_text("later, untagged\n")
    (repo / "scratch.txt").write_text("untracked\n")
    return repo


def do(source, tmp_path, tag="v0.1.0", **kw):
    return install.install("gate", tag, source, tmp_path / "opt", now=lambda: NOW, **kw)


def test_a_tag_installs_as_a_read_only_copy_of_the_tag(source, tmp_path):
    dest = do(source, tmp_path)
    assert dest == tmp_path / "opt/gate/0.1.0"
    assert (dest / "gate/common.py").read_text() == "c\n"  # the tag, not the tree
    assert not (dest / ".git").exists() and not (dest / "scratch.txt").exists()
    marker = json.loads((dest / install.MARKER).read_text())
    assert marker == {
        "product": "gate", "version": "0.1.0", "tag": "v0.1.0",
        "commit": git(source, "rev-parse", "v0.1.0^{commit}"),
        "source": str(source), "installed": "2026-12-17T00:00:00+00:00",
    }  # fmt: skip
    for path in [dest, dest / "gate", dest / "gate/common.py"]:
        assert not os.stat(path).st_mode & 0o222, path
    assert sorted(p.name for p in dest.parent.iterdir()) == ["0.1.0"]  # no partial
    assert not (dest.parent / "current").exists()  # installing never adopts


@pytest.mark.parametrize(
    "tag, why",
    [
        ("v9.9.9", "is not a tag"),
        ("main", "not a release tag"),
        ("0.1.0", "not a release tag"),
    ],
)
def test_untagged_or_odd_refs_are_refused(source, tmp_path, tag, why):
    with pytest.raises(install.InstallError, match=why):
        do(source, tmp_path, tag=tag)
    assert not (tmp_path / "opt/gate/0.1.0").exists()


def test_an_installed_version_is_never_replaced(source, tmp_path):
    do(source, tmp_path)
    with pytest.raises(install.InstallError, match="already installed"):
        do(source, tmp_path)


def test_an_unknown_product_is_refused(source, tmp_path):
    with pytest.raises(install.InstallError, match="unknown product"):
        install.install("bogus", "v0.1.0", source, tmp_path / "opt")


def test_sync_runs_uv_in_the_final_folder_and_a_failure_leaves_nothing(
    source, tmp_path
):
    calls = []

    def run(cmd, **kw):
        if cmd[0] == "uv":
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 1, "", "no lock")
        return subprocess.run(cmd, **kw)  # noqa: PLW1510 (callers pass check)

    with pytest.raises(install.InstallError, match="uv sync failed: no lock"):
        do(source, tmp_path, sync=True, run=run)
    assert calls == [["uv", "sync", "--frozen", "--no-dev", "--project", str(tmp_path / "opt/gate/0.1.0")]]  # fmt: skip
    assert list((tmp_path / "opt/gate").iterdir()) == []


def test_remove_tree_removes_a_read_only_install(source, tmp_path):
    dest = do(source, tmp_path)
    install.remove_tree(dest)
    assert not dest.exists()


def test_cli_installs_and_reports(source, tmp_path, capsys):
    code = install.main(["gate", "v0.1.0", "--source", str(source), "--opt", str(tmp_path / "opt")])  # fmt: skip
    assert code == 0 and "not adopted" in capsys.readouterr().out
    assert install.main(["gate", "v0.1.0", "--source", str(source), "--opt", str(tmp_path / "opt")]) == 1  # fmt: skip


# --[ prune ]-----------------------------------------------------------------


def fake_installs(opt: Path, name: str, versions: list, current: str | None):
    for v in versions:
        d = opt / name / v
        d.mkdir(parents=True)
        (d / install.MARKER).write_text("{}")
        install.make_read_only(d)
    if current:
        (opt / name / "current").symlink_to(current)


def names(folders: list) -> list:
    return [f"{f.parent.name}/{f.name}" for f in folders]


def test_prune_keeps_the_newest_by_version_not_by_name(tmp_path):
    opt = tmp_path / "opt"
    fake_installs(
        opt, "engine", ["0.1.0", "0.10.0", "0.2.0", "0.9.0", "0.1.1"], "0.10.0"
    )
    gone = install.prune(opt, keep=3)
    assert names(gone) == ["engine/0.1.0", "engine/0.1.1"]
    assert sorted(p.name for p in (opt / "engine").iterdir()) == [
        "0.10.0", "0.2.0", "0.9.0", "current",
    ]  # fmt: skip


def test_prune_never_removes_what_current_points_to(tmp_path):
    opt = tmp_path / "opt"
    fake_installs(opt, "gate", ["0.3.3", "0.3.4", "0.3.5", "0.3.6"], "0.3.3")
    gone = install.prune(opt, keep=1)
    assert names(gone) == ["gate/0.3.4", "gate/0.3.5"]
    assert (opt / "gate/current").resolve() == opt / "gate/0.3.3"


def test_prune_leaves_folders_install_did_not_make(tmp_path):
    opt = tmp_path / "opt"
    fake_installs(opt, "pets", ["0.1.0", "0.2.0"], "0.2.0")
    (opt / "pets/0.0.9").mkdir()  # no INSTALL.json
    (opt / "pets/.0.0.8.partial").mkdir()
    assert install.prune(opt, keep=1) == [opt / "pets/0.1.0"]
    assert (opt / "pets/0.0.9").is_dir() and (opt / "pets/.0.0.8.partial").is_dir()


def test_prune_dry_run_removes_nothing_and_keep_zero_is_refused(tmp_path):
    opt = tmp_path / "opt"
    fake_installs(opt, "cast", ["0.1.0", "0.2.0"], "0.2.0")
    assert install.prune(opt, keep=1, dry_run=True) == [opt / "cast/0.1.0"]
    assert (opt / "cast/0.1.0").is_dir()
    with pytest.raises(install.InstallError, match="at least 1"):
        install.prune(opt, keep=0)


def test_prune_cli_one_product(tmp_path, capsys):
    opt = tmp_path / "opt"
    fake_installs(opt, "engine", ["0.1.0", "0.1.1"], "0.1.1")
    fake_installs(opt, "gate", ["0.3.4", "0.3.5"], "0.3.5")
    argv = ["prune", "--keep", "1", "--product", "gate", "--opt", str(opt)]
    assert install.main(argv) == 0
    assert f"removed {opt / 'gate/0.3.4'}" in capsys.readouterr().out
    assert (opt / "engine/0.1.0").is_dir()
    assert install.main(argv) == 0
    assert "nothing to prune" in capsys.readouterr().out
