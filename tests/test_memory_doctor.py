# Doctor area `memory` (agent-memory 3.5).

import os
import stat
import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "bin"))

from doctor_checks import memory
from doctor_checks.core import AMBER, GREEN, RED


def binary(opt: Path, cloud="Cloud status: not configured (no effective server URL)"):
    path = opt / "3.7.2/engram"
    path.parent.mkdir(parents=True)
    path.write_text(
        f'#!/bin/sh\nif [ "$1" = version ]; then echo "engram 3.7.2"; else echo "{cloud}"; fi\n'
    )
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def stores(state: Path, *orgs):
    for org in orgs:
        (state / "memory" / org).mkdir(parents=True)


def levels(results):
    return {r.status for r in results}


def test_not_declared_reports_nothing(tmp_path):
    assert memory.check_stores({}, tmp_path / "s", tmp_path / "o") == []


def test_declared_and_healthy_is_green(tmp_path):
    binary(tmp_path / "opt")
    stores(tmp_path / "s", "agents")
    out = memory.check_stores({"engram": {}}, tmp_path / "s", tmp_path / "opt")
    assert levels(out) == {GREEN}


def test_missing_binary_is_red(tmp_path):
    stores(tmp_path / "s", "agents")
    out = memory.check_stores({"engram": {}}, tmp_path / "s", tmp_path / "opt")
    assert RED in levels(out)


def test_cloud_configured_is_red(tmp_path):
    binary(tmp_path / "opt", cloud="Cloud status: enabled, server https://x")
    stores(tmp_path / "s", "agents")
    out = memory.check_stores({"engram": {}}, tmp_path / "s", tmp_path / "opt")
    assert RED in levels(out)


def test_unwritable_store_is_red(tmp_path):
    binary(tmp_path / "opt")
    stores(tmp_path / "s", "agents")
    os.chmod(tmp_path / "s/memory/agents", 0o500)
    try:
        out = memory.check_stores({"engram": {}}, tmp_path / "s", tmp_path / "opt")
    finally:
        os.chmod(tmp_path / "s/memory/agents", 0o700)
    if os.geteuid() != 0:
        assert RED in levels(out)


def test_declared_without_stores_is_amber(tmp_path):
    binary(tmp_path / "opt")
    out = memory.check_stores({"engram": {}}, tmp_path / "s", tmp_path / "opt")
    assert AMBER in levels(out)
