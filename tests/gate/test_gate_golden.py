import json
from pathlib import Path

import pytest
from render_gate_golden import render

POINTER = Path.home() / ".config/retinue/instance"


def test_gate_messages_are_unchanged():
    if not POINTER.exists():
        pytest.skip("no operator instance on this machine")
    real = POINTER.resolve()
    golden_path = real / "golden/gate_renders.json"
    if not golden_path.exists():
        pytest.skip("operator instance has no gate goldens")
    golden = json.loads(golden_path.read_text())

    rendered = render(real)

    assert sorted(rendered) == sorted(golden)
    changed = [key for key in golden if rendered[key] != golden[key]]
    assert not changed, "messages changed: " + ", ".join(
        f"{key}\n  was: {golden[key]}\n  now: {rendered[key]}" for key in changed
    )
