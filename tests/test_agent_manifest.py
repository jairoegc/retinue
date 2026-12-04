import json
from pathlib import Path

import agent_manifest as am
import pytest


def repo_with(tmp_path: Path, data: dict, files: tuple = ()) -> Path:
    repo = tmp_path / "sample"
    repo.mkdir()
    for name in files:
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text("x\n")
    (repo / "agent.json").write_text(json.dumps(data))
    return repo


BASE = {"schema": 1, "name": "sample", "role_md": "ROLE.md"}


def test_valid_manifest_loads(tmp_path: Path) -> None:
    repo = repo_with(
        tmp_path,
        {
            **BASE,
            "description": "Sample agent",
            "defaults": {"toolsets": ["office"], "max_turns": 40, "tier": "fast"},
            "requires": {
                "clis": ["soffice"],
                "mcp": ["mail"],
                "python": "pyproject.toml",
            },
            "owns": ["data"],
            "gated_scripts": {"scripts/send.py": ["list"]},
            "persona": {"name": "Tally", "glyph": "T", "colour": "#aabbcc"},
        },
        files=("ROLE.md", "scripts/send.py"),
    )

    found = am.load(repo)

    assert found.name == "sample"
    assert found.role_md == repo / "ROLE.md"
    assert found.defaults == {"toolsets": ["office"], "max_turns": 40, "tier": "fast"}
    assert found.requires["clis"] == ("soffice",)
    assert found.gated_scripts == {"scripts/send.py": frozenset({"list"})}
    assert found.persona["name"] == "Tally"
    assert found.owns == ("data",)


def test_no_manifest_is_none(tmp_path: Path) -> None:
    assert am.load(tmp_path) is None


def test_unknown_key_names_key_and_file(tmp_path: Path) -> None:
    repo = repo_with(tmp_path, {**BASE, "persona_override": "x"}, files=("ROLE.md",))
    with pytest.raises(am.ManifestError, match=r"agent\.json.*persona_override"):
        am.load(repo)


def test_neither_role_nor_role_text(tmp_path: Path) -> None:
    repo = repo_with(tmp_path, {"schema": 1, "name": "sample"})
    with pytest.raises(am.ManifestError, match="one of `role` or `role_md`"):
        am.load(repo)


def test_missing_role_text_file(tmp_path: Path) -> None:
    repo = repo_with(tmp_path, BASE)
    with pytest.raises(am.ManifestError, match="ROLE.md"):
        am.load(repo)


@pytest.mark.parametrize("key", ["trusted_mcp", "providers", "home", "writes"])
def test_operator_keys_are_refused(tmp_path: Path, key: str) -> None:
    repo = repo_with(tmp_path, {**BASE, key: {}}, files=("ROLE.md",))
    with pytest.raises(am.ManifestError, match=f"`{key}` is the operator's"):
        am.load(repo)


def test_operator_key_inside_defaults_is_refused(tmp_path: Path) -> None:
    repo = repo_with(tmp_path, {**BASE, "defaults": {"trusted_mcp": {}}},
                     files=("ROLE.md",))  # fmt: skip
    with pytest.raises(am.ManifestError, match="operator's"):
        am.load(repo)


@pytest.mark.parametrize("script", ["git", "/usr/bin/git", "../other/run.py"])
def test_gated_script_must_be_inside_the_repo(tmp_path: Path, script: str) -> None:
    repo = repo_with(tmp_path, {**BASE, "gated_scripts": {script: ["push"]}},
                     files=("ROLE.md",))  # fmt: skip
    with pytest.raises(am.ManifestError, match="inside the repo"):
        am.load(repo)


def test_wrong_schema(tmp_path: Path) -> None:
    repo = repo_with(tmp_path, {**BASE, "schema": 2}, files=("ROLE.md",))
    with pytest.raises(am.ManifestError, match="schema"):
        am.load(repo)


def test_bad_json(tmp_path: Path) -> None:
    (tmp_path / "agent.json").write_text("{")
    with pytest.raises(am.ManifestError, match="not valid JSON"):
        am.load(tmp_path)


def test_bad_tier(tmp_path: Path) -> None:
    repo = repo_with(tmp_path, {**BASE, "defaults": {"tier": "huge"}},
                     files=("ROLE.md",))  # fmt: skip
    with pytest.raises(am.ManifestError, match="tier"):
        am.load(repo)


def test_persona_needs_a_name(tmp_path: Path) -> None:
    repo = repo_with(tmp_path, {**BASE, "persona": {"glyph": "T"}}, files=("ROLE.md",))
    with pytest.raises(am.ManifestError, match="persona needs"):
        am.load(repo)


def test_catalog_role_form(tmp_path: Path) -> None:
    repo = repo_with(tmp_path, {"schema": 1, "name": "admin", "role": "admin"})
    found = am.load(repo)
    assert found.role == "admin" and found.role_md is None


def test_gated_union_is_restrict_only() -> None:
    frozen = {"a.py": frozenset({"list", "show"}), "b.py": frozenset()}
    live = {"a.py": frozenset({"list", "send"}), "c.py": frozenset({"x"})}
    assert am.gated_union(frozen, live) == {
        "a.py": frozenset({"list"}),
        "b.py": frozenset(),
        "c.py": frozenset({"x"}),
    }


def test_sample_repo_loads_validates_and_is_standalone() -> None:
    from doctor_checks import manifests

    root = Path(__file__).resolve().parent.parent
    sample = root / "instance.example/agents/sample"
    manifest = am.load(sample)
    assert manifest is not None and manifest.persona["name"] == "Sample"
    assert manifests.standalone_breaches(sample, manifest.owns) == []
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((root / "docs/agent-manifest/v1.schema.json").read_text())
    jsonschema.validate(json.loads((sample / "agent.json").read_text()), schema)


# --[ role_flags: a role_md role's flags ]------------------------------------


def test_role_flags_with_role_text(tmp_path: Path) -> None:
    flags = {"persona": True, "devtask": False, "always_on": False}
    repo = repo_with(tmp_path, {**BASE, "role_flags": flags}, files=("ROLE.md",))
    assert am.load(repo).role_flags == flags


def test_role_flags_need_role_text(tmp_path: Path) -> None:
    repo = repo_with(tmp_path, {"schema": 1, "name": "x", "role": "docs",
                                "role_flags": {"persona": True}})  # fmt: skip
    with pytest.raises(am.ManifestError, match="`role_flags` needs `role_md`"):
        am.load(repo)


def test_role_flags_are_booleans(tmp_path: Path) -> None:
    repo = repo_with(tmp_path, {**BASE, "role_flags": {"devtask": "yes"}},
                     files=("ROLE.md",))  # fmt: skip
    with pytest.raises(am.ManifestError, match="role_flags.devtask"):
        am.load(repo)


def test_unknown_role_flag(tmp_path: Path) -> None:
    repo = repo_with(tmp_path, {**BASE, "role_flags": {"template": True}},
                     files=("ROLE.md",))  # fmt: skip
    with pytest.raises(am.ManifestError, match="unknown key `role_flags.template`"):
        am.load(repo)


def test_role_and_role_text_stay_exclusive(tmp_path: Path) -> None:
    repo = repo_with(tmp_path, {**BASE, "role": "docs"}, files=("ROLE.md",))
    with pytest.raises(am.ManifestError, match="not both"):
        am.load(repo)
