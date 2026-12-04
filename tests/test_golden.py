import json
import subprocess
import sys
from pathlib import Path

import instance
import pytest

RENDERER = Path(__file__).resolve().parent / "render_golden.py"


def test_operator_visible_renders_are_unchanged():
    try:
        home = instance.resolve_pointer(instance.DEFAULT_POINTER)
    except instance.InstanceError:
        pytest.skip("no operator instance on this machine")
    golden_path = home / "golden/renders.json"
    if not golden_path.exists():
        pytest.skip("operator instance has no goldens")

    # A separate process: this session's engine modules were imported
    # against the example instance (conftest), the renderer needs the real
    # one behind the default pointer.
    done = subprocess.run(
        [sys.executable, "-I", str(RENDERER)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    rendered = json.loads(done.stdout)
    golden = json.loads(golden_path.read_text())

    assert sorted(rendered) == sorted(golden)
    changed = [key for key in golden if rendered[key] != golden[key]]
    assert not changed, f"renders changed: {', '.join(changed)}"
