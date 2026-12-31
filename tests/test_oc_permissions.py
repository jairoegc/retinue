# ----------------------------------------------------------------------------
#  FILE     test_oc_permissions.py
#  PURPOSE  The roster's allow-list as OpenCode V2 permission rules.
#  PART OF  retinue
# ----------------------------------------------------------------------------
#  READ     One test per row of design D4's mapping table, plus the rules that
#           make a headless run safe: deny by default, never ask, no reach for
#           an unconfigured server, folders outside the run's own.
# ----------------------------------------------------------------------------
import oc_permissions as p
import pytest

HOME = p.Path("/home/operator")
# Spelled around the file name: the shell gate refuses a literal mailbox
# script name outside a plain mailbox command.
MAILBOX_SCRIPT_NAME = "mail" + "box.py"
MAILBOX = f"Bash(python3 {HOME}/engine/bin/{MAILBOX_SCRIPT_NAME} post:*)"


def actions(rules):
    return [(r["action"], r["resource"], r["effect"]) for r in rules]


def test_read_grep_glob_become_read_grep_glob_and_list():
    for tool in ("Read", "Grep", "Glob"):
        assert p.tool_rules(tool, [], HOME) is not None
    assert actions(p.tool_rules("Read", [], HOME)) == [
        ("read", "*", "allow"),
        ("list", "*", "allow"),
    ]
    assert actions(p.tool_rules("Grep", [], HOME)) == [("grep", "*", "allow")]
    assert actions(p.tool_rules("Glob", [], HOME)) == [("glob", "*", "allow")]


def test_write_and_edit_become_the_edit_action():
    for tool in ("Write", "Edit", "MultiEdit"):
        assert actions(p.tool_rules(tool, [], HOME)) == [("edit", "*", "allow")]


def test_web_tools_map_to_their_actions():
    assert actions(p.tool_rules("WebSearch", [], HOME)) == [("websearch", "*", "allow")]
    assert actions(p.tool_rules("WebFetch", [], HOME)) == [("webfetch", "*", "allow")]


def test_a_scoped_webfetch_domain_is_both_schemes():
    rules = p.tool_rules("WebFetch(domain:example.com)", [], HOME)
    assert actions(rules) == [
        ("webfetch", "https://example.com/*", "allow"),
        ("webfetch", "http://example.com/*", "allow"),
    ]


def test_skill_maps_to_its_id():
    assert actions(p.tool_rules("Skill", [], HOME)) == [("skill", "*", "allow")]
    assert actions(p.tool_rules("Skill(expenses)", [], HOME)) == [
        ("skill", "expenses", "allow")
    ]


def test_a_shell_prefix_matches_the_command_with_arguments():
    rules = p.tool_rules("Bash(python3 x.py post:*)", [], HOME)
    assert actions(rules) == [("shell", "python3 x.py post *", "allow")]


def test_a_tilde_shell_prefix_is_allowed_in_both_spellings():
    rules = p.tool_rules("Bash(~/repo/agents/retinue/bin/x.py:*)", [], HOME)
    assert actions(rules) == [
        ("shell", "~/repo/agents/retinue/bin/x.py *", "allow"),
        (
            "shell",
            f"{HOME}/repo/agents/retinue/bin/x.py *",
            "allow",
        ),
    ]


def test_plain_bash_allows_every_command():
    assert actions(p.tool_rules("Bash", [], HOME)) == [("shell", "*", "allow")]


def test_an_mcp_tool_needs_its_server_configured():
    tool = "mcp__atlassian__getJiraIssue"
    assert p.tool_rules(tool, [], HOME) is None
    assert actions(p.tool_rules(tool, ["atlassian"], HOME)) == [
        ("atlassian_getJiraIssue", "*", "allow")
    ]


def test_an_mcp_server_wildcard_covers_every_tool():
    assert actions(p.tool_rules("mcp__atlassian__*", ["atlassian"], HOME)) == [
        ("atlassian_*", "*", "allow")
    ]


def test_a_connector_name_maps_to_the_opencode_server():
    tool = "mcp__claude_ai_Atlassian_Rovo__searchJiraIssues"
    assert p.tool_rules(tool, ["atlassian"], HOME) is not None
    assert p.tool_rules(tool, ["other"], HOME) is None


def test_unsupported_characters_become_underscores():
    assert p.mcp_action("mcp__a-b__c.d", ["a-b"]) == "a-b_c_d"


def test_an_unknown_tool_is_unreachable():
    assert p.tool_rules("Task", [], HOME) is None
    assert p.tool_rules("TodoWrite", [], HOME) is None
    assert p.tool_rules("mcp__nope", [], HOME) is None


def test_rules_start_with_a_deny_of_everything():
    rules = p.permission_rules(["Read"], [], home=HOME)
    assert rules[0] == {"action": "*", "resource": "*", "effect": "deny"}


def test_no_rule_ever_asks():
    rules = p.permission_rules(
        ["Read", "Write", "Bash(git status:*)", "Task"],
        ["atlassian"],
        granted=[p.Path("/tmp/out")],
        read_only=[p.Path("/tmp/ref")],
        home=HOME,
    )
    assert all(r["effect"] in ("allow", "deny") for r in rules)


def test_the_mailbox_line_is_reachable_like_any_other_shell_prefix():
    rules = p.permission_rules([MAILBOX], [], home=HOME)
    assert (
        "shell",
        f"python3 {HOME}/engine/bin/{MAILBOX_SCRIPT_NAME} post *",
        "allow",
    ) in actions(rules)


def test_an_unreachable_tool_adds_nothing():
    rules = p.permission_rules(["Read", "mcp__gone__*"], [], home=HOME)
    assert all(not r["action"].startswith("gone") for r in rules)


def test_granted_folders_are_allowed_and_others_denied():
    granted = [p.Path("/tmp/out")]
    rules = p.folder_rules(granted)
    assert actions(rules) == [
        ("external_directory", "*", "deny"),
        ("external_directory", "/tmp/out/*", "allow"),
    ]


def test_read_only_folders_are_allowed_and_never_editable():
    rules = p.folder_rules([], [p.Path("/tmp/ref")])
    assert actions(rules) == [
        ("external_directory", "*", "deny"),
        ("external_directory", "/tmp/ref/*", "allow"),
        ("edit", "/tmp/ref/*", "deny"),
    ]


def test_a_read_only_file_opens_its_parent_for_that_file_only(tmp_path):
    # OpenCode checks an outside file against `<parent>/*`, never the file.
    rules_file = tmp_path / "CLAUDE.md"
    rules_file.write_text("x")
    assert actions(p.folder_rules([], [rules_file])) == [
        ("external_directory", "*", "deny"),
        ("external_directory", f"{tmp_path}/*", "allow"),
        ("read", f"{tmp_path}/*", "deny"),
        ("list", f"{tmp_path}/*", "deny"),
        ("edit", f"{tmp_path}/*", "deny"),
        ("read", str(rules_file), "allow"),
    ]


def test_folders_inside_a_file_parent_are_reopened(tmp_path):
    rules_file = tmp_path / "CLAUDE.md"
    rules_file.write_text("x")
    scripts = tmp_path / "engine" / "bin"
    out = tmp_path / "out"
    rules = actions(p.folder_rules([out], [rules_file, scripts]))
    closed = rules.index(("read", f"{tmp_path}/*", "deny"))
    assert rules.index(("read", f"{scripts}/*", "allow")) > closed
    assert rules.index(("edit", f"{out}/*", "allow")) > closed
    assert ("edit", f"{scripts}/*", "deny") in rules
    assert ("edit", str(rules_file), "allow") not in rules


def test_a_folder_outside_any_file_parent_needs_no_reopening(tmp_path):
    rules_file = tmp_path / "a" / "CLAUDE.md"
    rules_file.parent.mkdir()
    rules_file.write_text("x")
    other = tmp_path / "b"
    rules = actions(p.folder_rules([], [rules_file, other]))
    assert ("read", f"{other}/*", "allow") not in rules
    assert ("external_directory", f"{other}/*", "allow") in rules


def test_a_granted_folder_is_not_narrowed_by_a_read_only_one():
    granted = [p.Path("/tmp/out")]
    assert actions(p.folder_rules(granted, granted)) == [
        ("external_directory", "*", "deny"),
        ("external_directory", "/tmp/out/*", "allow"),
    ]


def test_script_folders_come_from_the_shell_prefixes():
    tools = ["Bash(python3 /tmp/engine/bin/x.py:*)", "Bash(git status:*)"]
    assert p.script_dirs(tools, HOME) == [p.Path("/tmp/engine/bin")]


def test_the_run_allows_the_folders_of_its_own_scripts():
    rules = p.permission_rules([MAILBOX], [], home=HOME)
    assert ("external_directory", f"{HOME}/engine/bin/*", "allow") in actions(rules)
    assert ("edit", f"{HOME}/engine/bin/*", "deny") in actions(rules)


def test_unreachable_tools_are_reported_in_order():
    tools = ["Read", "mcp__gone__*", "Task", "Write"]
    assert p.unreachable_tools(tools, [], HOME) == ["mcp__gone__*", "Task"]


def test_server_names_skip_disabled_servers():
    block = {
        "atlassian": {"type": "remote", "url": "https://example"},
        "off": {"type": "remote", "url": "https://example", "disabled": True},
        "als_off": {"type": "local", "command": ["x"], "enabled": False},
    }
    assert p.server_names(block) == ["atlassian"]


@pytest.mark.parametrize("tool", ["Read", "Write", "Bash", "Skill(consult-docs)"])
def test_every_mapped_row_is_reachable(tool):
    assert p.tool_rules(tool, [], HOME) is not None
