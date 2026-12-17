# release.py (engine-release-install D3): the adopted version per product.

import json

import pytest
import release


def write(tmp_path, data):
    path = tmp_path / "release.json"
    path.write_text(json.dumps(data))
    return path


GATE = {"version": "0.3.4", "commit": "c" * 40}


def test_no_file_is_none(tmp_path):
    assert release.read(tmp_path / "release.json") is None


def test_the_example_instance_has_none():
    # conftest points the instance at instance.example: tests never read
    # the operator's real release.json.
    assert release.read() is None


@pytest.mark.parametrize(
    "data, why",
    [
        ([], "products"),
        ({"products": {"bogus": GATE}}, "unknown product"),
        ({"products": {"gate": {"version": "0.3.4"}}}, "gate.commit"),
        ({"products": {"gate": {**GATE, "dev": 3}}}, "gate.dev"),
        ({"opt": 1, "products": {}}, "opt"),
    ],
)
def test_malformed_is_refused_with_why(tmp_path, data, why):
    with pytest.raises(release.ReleaseError, match=why):
        release.read(write(tmp_path, data))


def test_not_json_is_refused(tmp_path):
    (tmp_path / "release.json").write_text("{")
    with pytest.raises(release.ReleaseError, match="not JSON"):
        release.read(tmp_path / "release.json")


def test_product_dir_is_current_under_opt_or_the_dev_checkout(tmp_path):
    data = {"opt": str(tmp_path / "opt"), "products": {"gate": GATE}}
    assert release.product_dir("gate", data) == tmp_path / "opt/gate/current"
    assert release.product_dir("engine", data) is None
    data["products"]["gate"] = {**GATE, "dev": str(tmp_path / "src")}
    assert release.product_dir("gate", data) == tmp_path / "src"


def test_opt_defaults_under_home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert release.opt_dir(None) == tmp_path / ".local/opt/retinue"


def test_source_is_the_recorded_one_else_beside_the_engine(tmp_path):
    engine = tmp_path / "agents/retinue"
    assert release.source_dir("gate", None, engine) == tmp_path / "agents/retinue-gate"
    data = {"products": {"gate": {**GATE, "source": "/src/gate"}}}
    assert str(release.source_dir("gate", data, engine)) == "/src/gate"


def test_write_round_trips_and_refuses_malformed(tmp_path):
    path = tmp_path / "release.json"
    data = {"products": {"gate": GATE}}
    release.write(data, path)
    assert release.read(path) == data
    with pytest.raises(release.ReleaseError):
        release.write({"products": {"x": {}}}, path)
    assert release.read(path) == data  # untouched
    assert [p.name for p in tmp_path.iterdir()] == ["release.json"]
