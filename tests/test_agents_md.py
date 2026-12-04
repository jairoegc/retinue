# ----------------------------------------------------------------------------
#  FILE     test_agents_md.py
#  PURPOSE  Prove the CLAUDE.md flattener: imports, fences, cycles, CLI.
#  PART OF  retinue
#  CREATED  2026-11-10
# ----------------------------------------------------------------------------
#  READ     Only own-line `@<path>` is an import (design D1). Inline `@` in
#           prose such as planner@org must survive untouched.
# ----------------------------------------------------------------------------
"""Tests for bin/agents_md.py."""

import sys
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "bin"))

from agents_md import (
    GENERATED_MARKER,
    InstructionsError,
    compile_instructions,
    is_generated_mirror,
    main,
    missing_cards,
    named_cards,
    render_mirror,
)

# --[ helpers ]---------------------------------------------------------------


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def home(tmp_path, monkeypatch):
    # HOME points at a temp dir, so `~` imports never reach the real home.
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))
    return fake_home


# --[ order and nesting ]-----------------------------------------------------


def test_imports_are_inlined_in_reading_order(tmp_path):
    write(tmp_path / "root.md", "A\n@one.md\nC\n")
    write(tmp_path / "one.md", "ONE\n")

    text = compile_instructions(tmp_path / "root.md")

    assert text == "A\nONE\nC\n"


def test_nested_import_is_expanded_before_the_following_lines(tmp_path):
    write(tmp_path / "root.md", "@first.md\n@second.md\n")
    write(tmp_path / "first.md", "FIRST\n@third.md\nFIRST-END\n")
    write(tmp_path / "second.md", "SECOND\n")
    write(tmp_path / "third.md", "THIRD\n")

    text = compile_instructions(tmp_path / "root.md")

    assert text == "FIRST\nTHIRD\nFIRST-END\nSECOND\n"


def test_inlined_text_gets_exactly_one_newline_before_next_line(tmp_path):
    write(tmp_path / "root.md", "@blank.md\nAFTER\n")
    write(tmp_path / "blank.md", "BODY\n\n\n")

    text = compile_instructions(tmp_path / "root.md")

    assert text == "BODY\nAFTER\n"


# --[ paths ]-----------------------------------------------------------------


def test_tilde_import_expands_to_home_directory(tmp_path, home):
    write(home / "shared" / "rules.md", "RULES\n")
    write(tmp_path / "root.md", "@~/shared/rules.md\nEND\n")

    text = compile_instructions(tmp_path / "root.md")

    assert text == "RULES\nEND\n"


def test_relative_import_resolves_from_importing_file_directory(tmp_path):
    write(tmp_path / "root.md", "@sub/part.md\n")
    write(tmp_path / "sub" / "part.md", "PART\n@../shared.md\n")
    write(tmp_path / "shared.md", "SHARED\n")

    text = compile_instructions(tmp_path / "root.md")

    assert text == "PART\nSHARED\n"


# --[ fences and prose ]------------------------------------------------------


def test_import_line_inside_backtick_fence_is_kept_as_text(tmp_path):
    # No file is written for the import: a fenced line must never be read.
    source = "```\n@missing.md\n```\n"
    write(tmp_path / "root.md", source)

    text = compile_instructions(tmp_path / "root.md")

    assert text == source


def test_import_line_inside_tilde_fence_is_kept_as_text(tmp_path):
    source = "~~~text\n@missing.md\n~~~\n"
    write(tmp_path / "root.md", source)

    text = compile_instructions(tmp_path / "root.md")

    assert text == source


def test_inline_at_sign_in_prose_is_kept_as_text(tmp_path):
    source = "Ask planner@org about it.\nMail planner@acme\n@ alone\n"
    write(tmp_path / "root.md", source)

    text = compile_instructions(tmp_path / "root.md")

    assert text == source


# --[ errors ]----------------------------------------------------------------


def test_missing_import_error_names_file_line_and_path(tmp_path):
    write(tmp_path / "root.md", "one\ntwo\n@gone.md\n")

    with pytest.raises(InstructionsError) as info:
        compile_instructions(tmp_path / "root.md")

    message = str(info.value)
    assert "root.md" in message
    assert ":3" in message
    assert "gone.md" in message


def test_missing_root_file_raises_instructions_error(tmp_path):
    with pytest.raises(InstructionsError, match="nope.md"):
        compile_instructions(tmp_path / "nope.md")


def test_undecodable_import_raises_instructions_error(tmp_path):
    write(tmp_path / "root.md", "@bad.md\n")
    (tmp_path / "bad.md").write_bytes(b"\xff\xfe\x00broken")

    with pytest.raises(InstructionsError, match="bad.md"):
        compile_instructions(tmp_path / "root.md")


def test_self_cycle_error_names_the_chain(tmp_path):
    write(tmp_path / "self.md", "loop\n@self.md\n")

    with pytest.raises(InstructionsError) as info:
        compile_instructions(tmp_path / "self.md")

    message = str(info.value)
    assert "cycle" in message
    assert "self.md" in message


def test_indirect_cycle_error_names_the_chain(tmp_path):
    write(tmp_path / "a.md", "@b.md\n")
    write(tmp_path / "b.md", "@c.md\n")
    write(tmp_path / "c.md", "@a.md\n")

    with pytest.raises(InstructionsError) as info:
        compile_instructions(tmp_path / "a.md")

    message = str(info.value)
    assert "cycle" in message
    a, b, c = (tmp_path / name for name in ("a.md", "b.md", "c.md"))
    assert f"{a} -> {b} -> {c} -> {a}" in message


def _write_chain(directory: Path, hops: int) -> Path:
    # level0 imports level1, and so on up to level<hops> (plain text).
    for level in range(hops):
        write(directory / f"level{level}.md", f"LEVEL{level}\n@level{level + 1}.md\n")
    write(directory / f"level{hops}.md", "LEAF\n")
    return directory / "level0.md"


def test_chain_of_five_imports_below_root_is_ok(tmp_path):
    root = _write_chain(tmp_path, hops=5)

    text = compile_instructions(root)

    assert text.endswith("LEAF\n")


def test_chain_of_six_imports_below_root_fails(tmp_path):
    root = _write_chain(tmp_path, hops=6)

    with pytest.raises(InstructionsError, match="depth"):
        compile_instructions(root)


# --[ command line ]----------------------------------------------------------


def test_cli_prints_flattened_text_to_stdout(tmp_path, capsys):
    write(tmp_path / "root.md", "A\n@one.md\n")
    write(tmp_path / "one.md", "ONE\n")

    code = main([str(tmp_path / "root.md")])

    captured = capsys.readouterr()
    assert code == 0
    assert captured.out == "A\nONE\n"


def test_cli_writes_output_file_with_dash_o(tmp_path, capsys):
    write(tmp_path / "root.md", "A\n@one.md\n")
    write(tmp_path / "one.md", "ONE\n")
    out = tmp_path / "out" / "AGENTS.md"
    out.parent.mkdir()

    code = main([str(tmp_path / "root.md"), "-o", str(out)])

    assert code == 0
    # Changed on purpose: -o now writes the marked mirror, not plain text.
    assert out.read_text(encoding="utf-8") == f"{GENERATED_MARKER}\n\nA\nONE\n"
    assert capsys.readouterr().out == ""


def test_cli_error_exits_one_with_message_on_stderr(tmp_path, capsys):
    write(tmp_path / "root.md", "@gone.md\n")

    code = main([str(tmp_path / "root.md")])

    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert "gone.md" in captured.err


def test_cli_error_does_not_create_output_file(tmp_path, capsys):
    write(tmp_path / "root.md", "@gone.md\n")
    out = tmp_path / "AGENTS.md"

    code = main([str(tmp_path / "root.md"), "-o", str(out)])

    assert code == 1
    assert not out.exists()
    assert "gone.md" in capsys.readouterr().err


# --[ generated mirror marker ]-----------------------------------------------


def test_is_generated_mirror_true_for_marker_first_line():
    assert is_generated_mirror(f"{GENERATED_MARKER}\nbody\n")


def test_is_generated_mirror_skips_leading_blank_lines():
    assert is_generated_mirror(f"\n\n{GENERATED_MARKER}\nbody\n")


def test_is_generated_mirror_false_when_marker_is_not_first_line():
    assert not is_generated_mirror(f"# Rules\n{GENERATED_MARKER}\n")


def test_is_generated_mirror_false_for_plain_and_empty_text():
    assert not is_generated_mirror("# Rules\n")
    assert not is_generated_mirror("")


# --[ render_mirror ]--------------------------------------------------------


def test_render_mirror_is_marker_blank_line_then_flattened_text(tmp_path):
    write(tmp_path / "root.md", "A\n@one.md\n")
    write(tmp_path / "one.md", "ONE\n")

    assert render_mirror(tmp_path / "root.md") == f"{GENERATED_MARKER}\n\nA\nONE\n"


def test_render_mirror_ends_with_exactly_one_newline(tmp_path):
    write(tmp_path / "root.md", "A\n\n\n")

    assert render_mirror(tmp_path / "root.md").endswith("A\n")
    assert not render_mirror(tmp_path / "root.md").endswith("\n\n")


def test_render_mirror_is_recognised_as_generated_mirror(tmp_path):
    write(tmp_path / "root.md", "A\n")

    assert is_generated_mirror(render_mirror(tmp_path / "root.md"))


def test_render_mirror_raises_instructions_error_on_bad_import(tmp_path):
    write(tmp_path / "root.md", "@gone.md\n")

    with pytest.raises(InstructionsError, match="gone.md"):
        render_mirror(tmp_path / "root.md")


# --[ --check ]--------------------------------------------------------------


def test_check_fresh_mirror_exits_zero_and_prints_fresh(tmp_path, capsys):
    root = write(tmp_path / "CLAUDE.md", "A\n")
    out = write(tmp_path / "out.md", render_mirror(root))

    code = main([str(root), "-o", str(out), "--check"])

    assert code == 0
    assert capsys.readouterr().out == f"fresh: {out}\n"


def test_check_stale_mirror_exits_one_and_prints_stale(tmp_path, capsys):
    root = write(tmp_path / "CLAUDE.md", "A\n")
    out = write(tmp_path / "out.md", render_mirror(root))
    root.write_text("B\n", encoding="utf-8")

    code = main([str(root), "-o", str(out), "--check"])

    assert code == 1
    assert capsys.readouterr().out == f"stale: {out}\n"


def test_check_missing_mirror_exits_one_and_prints_missing(tmp_path, capsys):
    root = write(tmp_path / "CLAUDE.md", "A\n")
    out = tmp_path / "out.md"

    code = main([str(root), "-o", str(out), "--check"])

    assert code == 1
    assert capsys.readouterr().out == f"missing: {out}\n"
    assert not out.exists()


def test_check_defaults_to_sibling_agents_md(tmp_path, capsys):
    root = write(tmp_path / "CLAUDE.md", "A\n")
    write(tmp_path / "AGENTS.md", render_mirror(root))

    code = main([str(root), "--check"])

    assert code == 0
    assert capsys.readouterr().out == f"fresh: {tmp_path / 'AGENTS.md'}\n"


def test_check_never_writes_the_mirror(tmp_path):
    root = write(tmp_path / "CLAUDE.md", "A\n")
    out = write(tmp_path / "out.md", "old\n")

    main([str(root), "-o", str(out), "--check"])

    assert out.read_text(encoding="utf-8") == "old\n"


def test_check_flatten_error_exits_one_with_message_and_writes_nothing(
    tmp_path, capsys
):
    root = write(tmp_path / "CLAUDE.md", "@gone.md\n")
    out = tmp_path / "out.md"

    code = main([str(root), "-o", str(out), "--check"])

    captured = capsys.readouterr()
    assert code == 1
    assert "gone.md" in captured.err
    assert captured.out == ""
    assert not out.exists()


# --[ --max-bytes ]------------------------------------------------------------


def test_max_bytes_alone_passes_within_budget_and_prints_no_text(tmp_path, capsys):
    root = write(tmp_path / "CLAUDE.md", "abcd\n")

    code = main([str(root), "--max-bytes", "5"])

    assert code == 0
    assert capsys.readouterr().out == f"within budget: {root} is 5 bytes of 5\n"


def test_max_bytes_alone_fails_over_budget_naming_size_and_budget(tmp_path, capsys):
    root = write(tmp_path / "CLAUDE.md", "abcdef\n")

    code = main([str(root), "--max-bytes", "5"])

    assert code == 1
    assert capsys.readouterr().out == (
        f"over budget: {root} flattens to 7 bytes; the budget is 5\n"
    )


def test_max_bytes_counts_the_flattened_utf8_bytes(tmp_path, capsys):
    write(tmp_path / "part.md", "ñ\n")  # two bytes and a newline
    root = write(tmp_path / "CLAUDE.md", "@part.md\n")

    assert main([str(root), "--max-bytes", "3"]) == 0
    assert main([str(root), "--max-bytes", "2"]) == 1


def test_check_with_max_bytes_fails_over_budget_even_when_fresh(tmp_path, capsys):
    root = write(tmp_path / "CLAUDE.md", "abcdef\n")
    write(tmp_path / "AGENTS.md", render_mirror(root))

    code = main([str(root), "--check", "--max-bytes", "5"])

    out = capsys.readouterr().out
    assert code == 1
    assert "fresh:" in out and "7 bytes" in out and "budget is 5" in out


def test_check_with_max_bytes_passes_when_fresh_and_within(tmp_path, capsys):
    root = write(tmp_path / "CLAUDE.md", "A\n")
    write(tmp_path / "AGENTS.md", render_mirror(root))

    assert main([str(root), "--check", "--max-bytes", "100"]) == 0


def test_check_with_max_bytes_still_fails_a_stale_mirror(tmp_path, capsys):
    root = write(tmp_path / "CLAUDE.md", "A\n")
    write(tmp_path / "AGENTS.md", "old\n")

    assert main([str(root), "--check", "--max-bytes", "100"]) == 1


@pytest.mark.parametrize("value", ["0", "-3", "many"])
def test_max_bytes_must_be_a_positive_integer(tmp_path, value, capsys):
    root = write(tmp_path / "CLAUDE.md", "A\n")
    with pytest.raises(SystemExit) as exc:
        main([str(root), "--max-bytes", value])
    assert exc.value.code == 2


# --[ cards ]--------------------------------------------------------------------


def test_named_cards_are_found_with_or_without_backticks():
    text = (
        "- Funds requests: card: `cards/funds.md`\n"
        "card: cards/quotes.md\n"
        "a card is a short file\n"
        "card: <relative path>\n"
    )
    assert named_cards(text) == ["cards/funds.md", "cards/quotes.md"]


def test_missing_cards_are_those_absent_under_the_home(tmp_path):
    write(tmp_path / "cards/funds.md", "x\n")
    text = "card: `cards/funds.md`\ncard: `cards/gone.md`\n"
    assert missing_cards(text, tmp_path) == ["cards/gone.md"]
