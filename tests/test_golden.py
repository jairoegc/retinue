import json
import re
import subprocess
import sys
from pathlib import Path

import instance
import pytest

RENDERER = Path(__file__).resolve().parent / "render_golden.py"


# Renders name the engine's own scripts (`python3 <engine>/bin/<script>.py`):
# a worktree or an installed version (engine-release-install) renders the
# same, so the engine's folder is compared as a placeholder.
ENGINE_SCRIPT = re.compile(r"(python3 )\S+?(/bin/[\w.-]+\.py)")


def _engine_neutral(value):
    if isinstance(value, str):
        return ENGINE_SCRIPT.sub(r"\1<engine>\2", value)
    if isinstance(value, list):
        return [_engine_neutral(item) for item in value]
    if isinstance(value, dict):
        return {key: _engine_neutral(item) for key, item in value.items()}
    return value


def test_engine_neutral_hides_only_the_engine_folder():
    assert _engine_neutral(
        {"k": ["Bash(python3 /tmp/w/bin/x.py go:*)", "python3 -m y"]}
    ) == {"k": ["Bash(python3 <engine>/bin/x.py go:*)", "python3 -m y"]}
    assert _engine_neutral("run `python3 /a/b/bin/z.py` now") == (
        "run `python3 <engine>/bin/z.py` now"
    )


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
    rendered = _engine_neutral(json.loads(done.stdout))
    golden = _engine_neutral(json.loads(golden_path.read_text()))

    assert sorted(rendered) == sorted(golden)
    changed = [key for key in golden if rendered[key] != golden[key]]
    assert not changed, f"renders changed: {', '.join(changed)}"
