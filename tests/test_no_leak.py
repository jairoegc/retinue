import json
from pathlib import Path

import instance
import product
import publish
import pytest

# The engine has its own repo: its whole tree is scanned. The pets overlay
# (`retinue-pets`, beside the engine) is scanned the same way when it is
# checked out. The casts repo is scanned too, except for words the deny-list
# marks `cast:` (persona names are the cast's content). Words and `re:`
# patterns alike; bin/publish.py parses the list, and its `check` is the
# broader gate run before a publish (binary strings, path names, structure).
SKIP_PARTS = {
    ".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache",
    "node_modules", "target",
}  # fmt: skip


def real_instance_home() -> Path | None:
    try:
        return instance.resolve_pointer(instance.DEFAULT_POINTER)
    except instance.InstanceError:
        return None


def deny_entries(home: Path) -> list:
    """Every deny-list entry (bin/publish.py owns the format)."""
    return publish.read_deny_list(home / publish.DENY_FILE)


def patterns(entries: list, in_casts: bool) -> list:
    return publish.compile_entries(entries, in_casts)


def tree_files(root: Path) -> list:
    return [
        p for p in root.rglob("*")
        if p.is_file() and not SKIP_PARTS.intersection(p.relative_to(root).parts)
    ]  # fmt: skip


def hits_in(root: Path, compiled: list) -> list:
    hits = []
    for path in tree_files(root):
        text = path.read_text(errors="replace")
        for number, line in enumerate(text.splitlines(), start=1):
            for word, pattern in compiled:
                if pattern.search(line):
                    hits.append(f"{path.relative_to(root)}:{number}: {word}")
    return hits


def casts_root(home: Path) -> Path | None:
    # What gets published: the cast's source repo when release.json adopts
    # one (its install carries a local INSTALL.json), else the folder above
    # the cast instance.json names.
    import release

    try:
        data = release.read(home / release.FILE_NAME)
    except release.ReleaseError:
        data = None
    if data and "cast" in data.get("products", {}):
        return release.source_dir("cast", data, instance.ENGINE_HOME)
    cast = json.loads((home / "instance.json").read_text()).get("cast")
    return Path(cast).expanduser().parent if cast else None


@pytest.fixture
def home() -> Path:
    found = real_instance_home()
    if found is None or not (found / "deny-list.txt").exists():
        pytest.skip("no operator instance with a deny-list on this machine")
    return found


def test_engine_contains_no_deny_listed_identifier(home):
    hits = hits_in(instance.ENGINE_HOME, patterns(deny_entries(home), False))
    assert not hits, f"{len(hits)} deny-listed identifiers:\n" + "\n".join(hits)


def pets_root() -> Path:
    return instance.ENGINE_HOME.parent / product.unit("pets")


def pulse_installed() -> bool:
    return (
        Path.home() / ".config/systemd/user" / product.unit("pulse.service")
    ).exists()


def test_pets_repo_contains_no_deny_listed_identifier(home):
    # A machine that runs the pulse has the overlay checked out beside the
    # engine: a missing repo there is a wrong name, not a reason to skip.
    root = pets_root()
    if not root.is_dir():
        assert not pulse_installed(), f"the pulse is installed but {root} is missing"
        pytest.skip(f"no pets repo beside the engine ({root.name}): not scanned")
    files = tree_files(root)
    assert files, "the pets repo has no files to scan"
    hits = hits_in(root, patterns(deny_entries(home), False))
    assert not hits, f"{len(hits)} deny-listed identifiers:\n" + "\n".join(hits)


def test_casts_contain_no_deny_listed_identifier(home):
    root = casts_root(home)
    if root is None or not root.is_dir():
        pytest.skip("the instance names no cast on this machine")
    hits = hits_in(root, patterns(deny_entries(home), True))
    assert not hits, f"{len(hits)} deny-listed identifiers:\n" + "\n".join(hits)


def test_cast_prefix_is_denied_in_engine_only(tmp_path):
    (tmp_path / "deny-list.txt").write_text("# c\ncast:Zed\nacme\n")
    entries = deny_entries(tmp_path)
    assert [w for w, _ in patterns(entries, False)] == ["Zed", "acme"]
    assert [w for w, _ in patterns(entries, True)] == ["acme"]


def test_pattern_lines_are_honoured(tmp_path):
    (tmp_path / "deny-list.txt").write_text(
        "re:\\bACM-\\d+\\b\ncast:re:\\bzed\\d+\\b\n"
    )
    tree = tmp_path / "tree"
    (tree / "docs").mkdir(parents=True)
    (tree / "docs" / "a.md").write_text("fixes acm-42\nzed7 says hi\nACM-x\n")
    entries = deny_entries(tmp_path)
    assert hits_in(tree, patterns(entries, False)) == [
        "docs/a.md:1: \\bACM-\\d+\\b",
        "docs/a.md:2: \\bzed\\d+\\b",
    ]
    assert hits_in(tree, patterns(entries, True)) == ["docs/a.md:1: \\bACM-\\d+\\b"]
