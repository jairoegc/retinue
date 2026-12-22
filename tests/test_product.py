# The product name lives in bin/product.py and its plugin twins: the gate's
# gate/opencode/product.ts (the gate the engine runs with, 4.4) and the
# engine's opencode/product.ts. They must agree, or the gate would judge
# tools the plugin never registered.

import os
import re
from pathlib import Path

import product
import pytest

ENGINE = Path(__file__).resolve().parent.parent
GATE = Path(os.environ["RETINUE_GATE_DIR"])
TWINS = pytest.mark.parametrize(
    "twin", [GATE / "gate/opencode/product.ts", ENGINE / "opencode/product.ts"]
)


@TWINS
def test_the_plugin_twin_has_the_same_name(twin):
    match = re.search(r'export const NAME = "([^"]+)"', Path(twin).read_text())
    assert match and match.group(1) == product.NAME


@TWINS
def test_the_plugin_twin_lists_the_same_tools(twin):
    match = re.search(r"export const TOOLS = \[([^\]]*)\]", Path(twin).read_text())
    assert match
    assert tuple(re.findall(r'"([a-z_]+)"', match.group(1))) == product.TOOLS


def test_identifiers_derive_from_the_name():
    assert product.env("AGENT") == product.NAME.upper() + "_AGENT"
    assert product.unit("pulse.service") == product.NAME + "-pulse.service"
    assert product.tool("spawn") == product.NAME + "_spawn"


def test_folders_follow_home_at_call_time(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert product.state_dir() == tmp_path / ".local/state" / product.NAME
    assert product.data_dir() == tmp_path / ".local/share" / product.NAME
    assert product.pointer() == tmp_path / ".config" / product.NAME / "instance"
