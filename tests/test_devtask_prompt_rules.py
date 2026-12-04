"""The example instance's dev-task prompts carry the effort rules.

Sizing by a resume test, the six-item risk line, two attempts then a
partial report, and a closing block with observed evidence
(effort-routing spec, brief-followthrough).
"""

from pathlib import Path

import pytest

PROMPTS = Path(__file__).resolve().parent.parent / "instance.example" / "prompts"


@pytest.mark.parametrize("name", ["dev-task.txt", "dev-task-copilot.txt"])
def test_dev_task_prompt_carries_the_effort_rules(name):
    text = (PROMPTS / name).read_text()
    for needle in (
        "resume test",
        "File or line counts never decide",
        "(6) no test would catch a regression",
        "`status: partial`",
        "`Risk:`",
        "never claim done without it",
    ):
        assert needle in text, needle
