"""Task 4.1: the canonical draft id (design D4).

Pins the golden ids that can be reproduced from the repo, and the rules of
the canonical form: edge whitespace of a CR-free Code Mode payload is dropped;
a payload with a CR keeps its exact bytes; nothing else is normalised.
"""

import hashlib
import json
import sys

from gate_helpers import HOOKS_DIR

sys.path.insert(0, str(HOOKS_DIR))
from common import canonical_input, draft_id

MCP_UNKNOWN_EXECUTE = "mcp__unknown__execute"


def raw_id(tool_name: str, tool_input: dict) -> str:
    """The id as computed before the canonical form existed."""
    canonical = json.dumps(
        {"tool": tool_name, "input": tool_input}, sort_keys=True, ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode()).hexdigest()[:12]


# --- golden ids -------------------------------------------------------------


def test_bash_golden_is_unchanged():
    # The id recorded in the upgrade canary: `git push origin dev`.
    assert draft_id("Bash", {"command": "git push origin dev"}) == "699545385edc"


def test_non_execute_ids_equal_the_raw_hash():
    for name, tool_input in [
        ("Bash", {"command": "  ls  \n"}),
        ("Write", {"file_path": "/a", "content": "x\r\n"}),
        ("mcp__probe__echo", {"text": "t\n"}),
    ]:
        assert draft_id(name, tool_input) == raw_id(name, tool_input)


def test_crlf_execute_keeps_its_exact_bytes_id():
    code = 'await tools.shell({ command: "ls" })\r\nreturn 1'
    assert draft_id(MCP_UNKNOWN_EXECUTE, {"code": code}) == raw_id(
        MCP_UNKNOWN_EXECUTE, {"code": code}
    )


def test_crlf_execute_keeps_its_id_even_with_edge_whitespace():
    code = '\r\n  await tools.shell({ command: "ls" })\r\n'
    assert draft_id(MCP_UNKNOWN_EXECUTE, {"code": code}) == raw_id(
        MCP_UNKNOWN_EXECUTE, {"code": code}
    )


def test_lone_cr_execute_keeps_its_exact_bytes_id():
    code = "await tools.shell({ command: 'ls' })\r"
    assert draft_id(MCP_UNKNOWN_EXECUTE, {"code": code}) == raw_id(
        MCP_UNKNOWN_EXECUTE, {"code": code}
    )


# --- what the canonical form does -----------------------------------------


def test_edge_whitespace_variants_share_one_id():
    base = 'await tools.shell({ command: "ls" })'
    variants = [base, base + "\n", "\n" + base, "  " + base + "\t\n\n"]
    assert len({draft_id(MCP_UNKNOWN_EXECUTE, {"code": v}) for v in variants}) == 1


def test_canonical_input_trims_only_the_code_key():
    out = canonical_input(MCP_UNKNOWN_EXECUTE, {"code": "  x  ", "extra": " y "})
    assert out == {"code": "x", "extra": " y "}


def test_interior_whitespace_is_not_merged():
    a = 'await tools.shell({ command: "ls" })'
    b = 'await tools.shell({   command:   "ls"   })'
    assert draft_id(MCP_UNKNOWN_EXECUTE, {"code": a}) != draft_id(
        MCP_UNKNOWN_EXECUTE, {"code": b}
    )


def test_string_contents_and_quote_style_are_not_merged():
    a = 'await tools.shell({ command: "ls" })'
    b = "await tools.shell({ command: 'ls' })"
    assert draft_id(MCP_UNKNOWN_EXECUTE, {"code": a}) != draft_id(
        MCP_UNKNOWN_EXECUTE, {"code": b}
    )


def test_comments_are_not_merged():
    a = 'await tools.shell({ command: "ls" })'
    b = '// note\nawait tools.shell({ command: "ls" })'
    assert draft_id(MCP_UNKNOWN_EXECUTE, {"code": a}) != draft_id(
        MCP_UNKNOWN_EXECUTE, {"code": b}
    )


def test_a_different_argument_gives_a_different_id():
    a = 'await tools.opencode.session_rename({ title: "one" })'
    b = 'await tools.opencode.session_rename({ title: "two" })'
    c = 'await tools.shell({ command: "rm -rf ~" })'
    d = 'await tools.shell({ command: "ls" })'
    ids = {draft_id(MCP_UNKNOWN_EXECUTE, {"code": x}) for x in (a, b, c, d)}
    assert len(ids) == 4


def test_a_different_tool_name_gives_a_different_id():
    code = 'await tools.shell({ command: "ls" })'
    assert draft_id("mcp__unknown__execute", {"code": code}) != draft_id(
        "mcp__other__execute", {"code": code}
    )


def test_an_extra_input_key_gives_a_different_id():
    code = 'await tools.shell({ command: "ls" })'
    assert draft_id(MCP_UNKNOWN_EXECUTE, {"code": code}) != draft_id(
        MCP_UNKNOWN_EXECUTE, {"code": code, "extra": 1}
    )


def test_non_string_code_is_left_alone():
    assert canonical_input(MCP_UNKNOWN_EXECUTE, {"code": 5}) == {"code": 5}
