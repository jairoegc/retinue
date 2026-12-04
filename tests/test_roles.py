import json
from pathlib import Path

import pytest

import roles

ENGINE = Path(__file__).resolve().parent.parent


def write_role(
    base: Path, name: str, manifest: dict, role_md: str | None = None
) -> Path:
    folder = base / "roles" / name
    folder.mkdir(parents=True)
    (folder / "role.json").write_text(json.dumps(manifest))
    if role_md is not None:
        (folder / "role.md").write_text(role_md)
    return folder


def test_load_catalog_reads_engine_roles(tmp_path: Path) -> None:
    engine = tmp_path / "engine"
    write_role(engine, "planner", {"persona": True}, role_md="# Planner\n")

    catalog = roles.load_catalog(engine, tmp_path / "instance")

    assert set(catalog) == {"planner"}
    assert catalog["planner"].persona is True
    assert catalog["planner"].source == "engine"
    assert catalog["planner"].role_md == engine / "roles" / "planner" / "role.md"


def test_load_catalog_reads_custom_instance_role(tmp_path: Path) -> None:
    engine = tmp_path / "engine"
    instance = tmp_path / "instance"
    write_role(instance, "bookkeeper", {"persona": False, "devtask": False})

    catalog = roles.load_catalog(engine, instance)

    assert catalog["bookkeeper"].source == "instance"
    assert catalog["bookkeeper"].role_md is None


def test_custom_role_cannot_reuse_engine_name(tmp_path: Path) -> None:
    engine = tmp_path / "engine"
    instance = tmp_path / "instance"
    write_role(engine, "planner", {})
    write_role(instance, "planner", {})

    with pytest.raises(roles.RoleError, match="planner"):
        roles.load_catalog(engine, instance)


def test_missing_role_json_is_refused(tmp_path: Path) -> None:
    engine = tmp_path / "engine"
    (engine / "roles" / "docs").mkdir(parents=True)

    with pytest.raises(roles.RoleError, match="docs.*role.json"):
        roles.load_catalog(engine, tmp_path / "instance")


def test_unknown_manifest_key_is_refused(tmp_path: Path) -> None:
    engine = tmp_path / "engine"
    write_role(engine, "docs", {"persona": True, "colour": "red"})

    with pytest.raises(roles.RoleError, match="colour"):
        roles.load_catalog(engine, tmp_path / "instance")


def test_declared_template_must_exist(tmp_path: Path) -> None:
    engine = tmp_path / "engine"
    write_role(engine, "developer", {"template": True})

    with pytest.raises(roles.RoleError, match="template"):
        roles.load_catalog(engine, tmp_path / "instance")


def test_declared_template_present_is_accepted(tmp_path: Path) -> None:
    engine = tmp_path / "engine"
    folder = write_role(engine, "developer", {"template": True})
    (folder / "template").mkdir()

    catalog = roles.load_catalog(engine, tmp_path / "instance")

    assert catalog["developer"].template == folder / "template"


def test_missing_instance_roles_folder_is_fine(tmp_path: Path) -> None:
    engine = tmp_path / "engine"
    write_role(engine, "gate", {"persona": True})

    assert set(roles.load_catalog(engine, tmp_path / "nowhere")) == {"gate"}


# --[ overrides ]--------------------------------------------------------------


def test_undeclared_instance_over_engine_names_role_and_sources(tmp_path: Path) -> None:
    write_role(tmp_path / "engine", "planner", {})
    write_role(tmp_path / "inst", "planner", {})

    with pytest.raises(
        roles.RoleError, match="'planner'.*instance and engine.*role:planner"
    ):
        roles.load_catalog(tmp_path / "engine", tmp_path / "inst")


def test_declared_override_takes_the_earlier_source(tmp_path: Path) -> None:
    engine = tmp_path / "engine"
    write_role(engine, "planner", {})
    write_role(tmp_path / "inst", "planner", {"persona": True})

    catalog = roles.load_catalog(engine, tmp_path / "inst", ["role:planner"])

    assert catalog["planner"].source == "instance"
    assert catalog["planner"].persona is True


def test_catalog_order_is_engine_then_instance(tmp_path: Path) -> None:
    engine = tmp_path / "engine"
    write_role(engine, "planner", {})
    write_role(engine, "gate", {})
    write_role(tmp_path / "inst", "bookkeeper", {})

    catalog = roles.load_catalog(engine, tmp_path / "inst")

    assert list(catalog) == ["gate", "planner", "bookkeeper"]


def test_roles_has_no_packs_source() -> None:
    # dissolve-packs: the catalog takes no packs argument.
    import inspect

    params = inspect.signature(roles.load_catalog).parameters
    assert list(params) == ["engine_dir", "instance_dir", "overrides"]
