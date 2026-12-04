"""The publish gate: deny-list format, check rules, export.

Every sample that a structural rule must flag is assembled at runtime, so
`publish check` over the engine itself does not flag this file.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import instance
import publish
import pytest

ENGINE = Path(__file__).resolve().parent.parent
DENY = """\
# synthetic deny-list
acme
globex corp
cast:Zorblax
re:\\bACM-\\d+\\b
cast:re:\\bzorb\\d+\\b
"""
AT = "@"
HOME = "/" + "home/"
USERS = "/" + "Users/"
WIN = "C:" + "\\Users\\"


def ip(*octets) -> str:
    return ".".join(str(o) for o in octets)


@pytest.fixture
def home(tmp_path, monkeypatch) -> Path:
    found = tmp_path / "instance"
    shutil.copytree(ENGINE / "instance.example", found)
    (found / "deny-list.txt").write_text(DENY)
    monkeypatch.setattr(publish, "instance_home", lambda: found)
    return found


def make_repo(root: Path, files: dict) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    return root


def check(tmp_path, files: dict, casts: bool = False) -> list:
    repo = make_repo(tmp_path / "repo", files)
    return publish.check_repo(repo, casts)


def rules(findings) -> list:
    return [(f.rule, f.match) for f in findings]


# --[ the deny-list format ]---------------------------------------------------


def test_parse_reads_words_patterns_and_cast_marks():
    entries = publish.parse_deny_list(DENY)
    assert entries == [
        publish.DenyEntry("acme"),
        publish.DenyEntry("globex corp"),
        publish.DenyEntry("Zorblax", cast=True),
        publish.DenyEntry(r"\bACM-\d+\b", regex=True),
        publish.DenyEntry(r"\bzorb\d+\b", cast=True, regex=True),
    ]


def test_a_bad_pattern_names_the_line_not_the_entry():
    with pytest.raises(publish.PublishError) as err:
        publish.parse_deny_list("acme\nre:sec(ret\n")
    assert "line 2" in str(err.value)
    assert "sec(ret" not in str(err.value)


def test_cast_entries_apply_to_the_engine_only():
    entries = publish.parse_deny_list(DENY)
    engine = [text for text, _ in publish.compile_entries(entries, False)]
    casts = [text for text, _ in publish.compile_entries(entries, True)]
    assert "Zorblax" in engine and r"\bzorb\d+\b" in engine
    assert casts == ["acme", "globex corp", r"\bACM-\d+\b"]


# --[ check: the deny-list ]---------------------------------------------------


def test_a_word_matches_whole_and_in_any_case(home, tmp_path):
    found = check(tmp_path, {"a.txt": "x\nThe ACME team\nacmeish acme_x\n"})
    assert [f.render() for f in found] == ["a.txt:2: deny-list: ACME"]


def test_a_phrase_matches(home, tmp_path):
    found = check(tmp_path, {"a.txt": "we sold to Globex Corp.\n"})
    assert rules(found) == [("deny-list", "Globex Corp")]


def test_a_pattern_matches_and_prints_the_match(home, tmp_path):
    found = check(tmp_path, {"a.md": "fixes acm-12 and ACM-345\nACM-x\n"})
    assert rules(found) == [("deny-list", "acm-12"), ("deny-list", "ACM-345")]


def test_cast_words_and_patterns_are_allowed_in_the_casts(home, tmp_path):
    files = {"card.md": "Zorblax speaks; zorb7 nods; acme pays\n"}
    engine = check(tmp_path / "e", files)
    casts = check(tmp_path / "c", files, casts=True)
    assert {m for _, m in rules(engine)} == {"Zorblax", "zorb7", "acme"}
    assert rules(casts) == [("deny-list", "acme")]


def test_binary_files_are_scanned_by_their_strings(home, tmp_path):
    blob = b"\x89PNG\0\x01\x02" + b"made-by-acme" + b"\0ab\0"
    found = check(tmp_path, {"icon.png": blob})
    assert rules(found) == [("deny-list", "acme")]
    assert found[0].where == "byte 7"


def test_path_names_are_scanned(home, tmp_path):
    found = check(tmp_path, {"fixtures/acme/notes.txt": "nothing\n"})
    assert [f.render() for f in found] == [
        "fixtures/acme/notes.txt:name: deny-list: acme"
    ]


def test_untracked_files_are_not_scanned(home, tmp_path):
    repo = make_repo(tmp_path / "repo", {"a.txt": "clean\n"})
    (repo / "loose.txt").write_text("acme\n")
    assert publish.check_repo(repo, False) == []


# --[ check: structural rules ]------------------------------------------------


@pytest.mark.parametrize(
    "line",
    [
        f"cd {HOME}alice/work",
        f"see {HOME}alice",
        f'"{USERS}alice/Library"',
        f"{WIN}alice\\Desktop",
    ],
)
def test_home_paths_are_flagged(home, tmp_path, line):
    assert [r for r, _ in rules(check(tmp_path, {"a.txt": line}))] == ["home-path"]


@pytest.mark.parametrize(
    "line",
    [
        f"{HOME}user/x",
        f"{HOME}<user>/x",
        f"{HOME}$USER/x",
        f"{HOME}${{USER}}/x",
        f"{HOME}runner/work",
        f"{HOME}you/.config",
        f"{USERS}me/x",
        f"{HOME}example/x",
        f"{HOME}*/x",
        f"the {HOME} folder",
        "~/repo/agents",
    ],
)
def test_placeholder_home_paths_pass(home, tmp_path, line):
    assert check(tmp_path, {"a.txt": line}) == []


@pytest.mark.parametrize(
    "address", [f"alice{AT}corp.io", f"a.b+tag{AT}mail.co.uk"]
)  # fmt: skip
def test_emails_are_flagged(home, tmp_path, address):
    found = check(tmp_path, {"a.txt": f"mail <{address}>\n"})
    assert rules(found) == [("email", address)]


@pytest.mark.parametrize(
    "address",
    [
        f"dev{AT}example.com",
        f"dev{AT}lists.example.org",
        f"dev{AT}example.net",
        f"dev{AT}shop.example",
        f"noreply{AT}corp.io",
        f"12345+bot{AT}users.noreply.github.com",
    ],
)
def test_allowed_emails_pass(home, tmp_path, address):
    assert check(tmp_path, {"a.txt": f"mail {address}\n"}) == []


def test_decorators_pins_imports_and_units_are_not_emails(home, tmp_path):
    files = {
        "a.py": "@pytest.fixture\nnpm i left-pad@1.3.0\n"
        f"see n{AT}notes.md\nunit job{AT}tck-1.service\n"
    }
    assert check(tmp_path, files) == []


@pytest.mark.parametrize("address", [ip(10, 1, 2, 3), ip(192, 168, 1, 20)])
def test_private_and_public_ips_are_flagged(home, tmp_path, address):
    found = check(tmp_path, {"a.txt": f"host {address}.\n"})
    assert rules(found) == [("ip", address)]


@pytest.mark.parametrize(
    "line",
    [
        ip(127, 0, 0, 1),
        ip(127, 9, 9, 9),
        ip(0, 0, 0, 0),
        ip(192, 0, 2, 5),
        ip(198, 51, 100, 7),
        ip(203, 0, 113, 9),
        "version " + ip(1, 2, 3, 4, 5),
        "build " + ip(300, 1, 2, 3),
        "semver " + ip(1, 2, 3),
        "v" + ip(10, 20, 30, 40) + "0",
    ],
)
def test_allowed_ips_and_version_strings_pass(home, tmp_path, line):
    assert check(tmp_path, {"a.txt": line}) == []


# --[ check: the command ]-----------------------------------------------------


def test_check_exits_1_with_findings_and_a_summary(home, tmp_path, capsys):
    repo = make_repo(
        tmp_path / "repo", {"a.txt": f"acme\nACM-1\n{HOME}alice/\n"}
    )  # fmt: skip
    assert publish.main(["check", str(repo)]) == 1
    out = capsys.readouterr().out
    assert "a.txt:1: deny-list: acme" in out
    assert out.strip().endswith("3 findings: deny-list 2, home-path 1")
    assert r"\bACM" not in out  # the pattern itself is never printed


def test_check_exits_0_when_clean(home, tmp_path, capsys):
    repo = make_repo(tmp_path / "repo", {"a.txt": "hello\n"})
    assert publish.main(["check", str(repo)]) == 0
    assert "clean: 0 findings" in capsys.readouterr().out


def test_check_json(home, tmp_path, capsys):
    repo = make_repo(tmp_path / "repo", {"a.txt": "acme\n"})
    assert publish.main(["check", str(repo), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["clean"] is False
    assert payload["counts"] == {"deny-list": 1}
    assert payload["findings"] == [
        {"path": "a.txt", "where": "1", "rule": "deny-list", "match": "acme"}
    ]


def test_check_refuses_without_a_deny_list(home, tmp_path, caplog):
    (home / "deny-list.txt").unlink()
    repo = make_repo(tmp_path / "repo", {"a.txt": "hello\n"})
    assert publish.main(["check", str(repo)]) == 2
    assert "refuses to run" in caplog.text


def test_check_refuses_without_an_instance(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(instance, "DEFAULT_POINTER", tmp_path / "missing")
    repo = make_repo(tmp_path / "repo", {"a.txt": "hello\n"})
    assert publish.main(["check", str(repo)]) == 2
    assert "no instance" in caplog.text


def test_check_refuses_a_folder_that_is_not_a_repo(home, tmp_path):
    (tmp_path / "plain").mkdir()
    assert publish.main(["check", str(tmp_path / "plain")]) == 2


# --[ export ]-----------------------------------------------------------------

IDENTITY = {"name": "Product", "email": "noreply@example.com"}


def set_publish(home: Path, repo: Path | None, identity: dict | None) -> None:
    data = json.loads((home / "instance.json").read_text())
    block: dict = {"allowed": [str(repo)] if repo else []}
    if identity is not None:
        block["identity"] = identity
    data["publish"] = block
    (home / "instance.json").write_text(json.dumps(data))


def clean_repo(tmp_path) -> Path:
    repo = make_repo(
        tmp_path / "engine",
        {"README.md": "# Product\n", "bin/run.sh": "#!/bin/sh\necho hi\n"},
    )
    os.chmod(repo / "bin/run.sh", 0o755)
    os.symlink("README.md", repo / "LINK.md")
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    return repo


def git_out(repo: Path, *args) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout


def test_export_refuses_a_repo_not_listed(home, tmp_path, caplog):
    repo = clean_repo(tmp_path)
    set_publish(home, None, IDENTITY)
    assert publish.main(["export", str(repo), str(tmp_path / "out")]) == 2
    assert "is private" in caplog.text
    assert not (tmp_path / "out").exists()


def test_export_refuses_a_dest_that_is_not_empty(home, tmp_path, caplog):
    repo = clean_repo(tmp_path)
    set_publish(home, repo, IDENTITY)
    dest = tmp_path / "out"
    dest.mkdir()
    (dest / "keep.txt").write_text("mine\n")
    assert publish.main(["export", str(repo), str(dest)]) == 2
    assert "not empty" in caplog.text
    assert sorted(p.name for p in dest.iterdir()) == ["keep.txt"]


def test_export_refuses_without_an_identity(home, tmp_path, caplog):
    repo = clean_repo(tmp_path)
    set_publish(home, repo, None)
    assert publish.main(["export", str(repo), str(tmp_path / "out")]) == 2
    assert "publish.identity" in caplog.text


def test_export_makes_one_clean_commit(home, tmp_path):
    repo = clean_repo(tmp_path)
    set_publish(home, repo, IDENTITY)
    dest = tmp_path / "empty-dest"
    dest.mkdir()
    assert publish.main(["export", str(repo), str(dest)]) == 0
    assert git_out(dest, "rev-list", "--count", "HEAD").strip() == "1"
    assert git_out(dest, "branch", "--show-current").strip() == "main"
    meta = git_out(dest, "log", "-1", "--format=%an|%ae|%cn|%ce|%s")
    assert meta.strip() == (
        "Product|noreply@example.com|Product|noreply@example.com|Initial public release"
    )
    assert git_out(dest, "remote").strip() == ""
    assert os.access(dest / "bin/run.sh", os.X_OK)
    assert not os.access(dest / "README.md", os.X_OK)
    assert os.readlink(dest / "LINK.md") == "README.md"
    files = git_out(dest, "ls-files").split()
    assert files == ["LINK.md", "README.md", "bin/run.sh"]


def test_export_of_a_dirty_tree_commits_nothing(home, tmp_path, capsys):
    repo = make_repo(tmp_path / "engine", {"a.txt": "acme\n"})
    set_publish(home, repo, IDENTITY)
    dest = tmp_path / "out"
    assert publish.main(["export", str(repo), str(dest)]) == 1
    assert "a.txt:1: deny-list: acme" in capsys.readouterr().out
    assert (dest / "a.txt").exists() and not (dest / ".git").exists()


@pytest.mark.parametrize(
    "identity, rule",
    [
        ({"name": "Acme Bot", "email": "noreply@example.com"}, "deny-list"),
        ({"name": "Product", "email": f"release{AT}corp.io"}, "email"),
    ],
)
def test_export_drops_a_commit_whose_metadata_leaks(
    home, tmp_path, capsys, identity, rule
):
    repo = clean_repo(tmp_path)
    set_publish(home, repo, identity)
    dest = tmp_path / "out"
    assert publish.main(["export", str(repo), str(dest)]) == 1
    out = capsys.readouterr().out
    assert "<commit>:" in out and f": {rule}: " in out
    assert not (dest / ".git").exists()
