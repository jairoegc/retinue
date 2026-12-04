# ----------------------------------------------------------------------------
#  FILE     test_provider_policy_tools.py
#  PURPOSE  The checker refuses an OpenCode agent whose tools no run reaches.
#  PART OF  retinue
# ----------------------------------------------------------------------------
#  READ     Design D5: an agent cannot move to OpenCode while it names a tool
#           the run cannot reach. The reachable set is the built-ins, the MCP
#           servers the folder declares, and the mapped connectors.
# ----------------------------------------------------------------------------
import provider_policy

ORGS = ("alpha",)
ORDER = ["free", "deepseek", "codex", "copilot", "subscription"]


def _roster(tools, **agent_fields) -> dict:
    agent = {
        "org": "alpha",
        "phone": False,
        "provider": "deepseek",
        "harness": "opencode",
        "model": "deepseek/deepseek-chat",
        "allowed_tools": list(tools),
    }
    agent.update(agent_fields)
    return {
        "org_providers": {"alpha": list(ORDER)},
        "agents": {"dev@alpha": agent},
    }


def _messages(tools, servers=(), **agent_fields) -> list[str]:
    found = provider_policy.agent_problems(
        _roster(tools, **agent_fields),
        "dev@alpha",
        ORGS,
        servers_of=lambda agent: servers,
    )
    return [problem.message for problem in found]


def test_builtins_are_reachable():
    assert _messages(["Read", "Grep", "Glob", "Write", "Edit", "Skill"]) == []


def test_a_claude_only_tool_is_reported():
    messages = _messages(["Read", "Task"])
    assert len(messages) == 1
    assert "Task" in messages[0]
    assert "opencode" in messages[0]


def test_a_mcp_tool_needs_its_server_declared():
    tool = "mcp__atlassian__getJiraIssue"
    assert _messages([tool], servers=()) != []
    assert _messages([tool], servers=["atlassian"]) == []


def test_a_connector_name_is_reachable_through_its_mapped_server():
    tool = "mcp__claude_ai_Atlassian_Rovo__*"
    assert _messages([tool], servers=()) != []
    assert _messages([tool], servers=["atlassian"]) == []


def test_an_unmapped_connector_is_reported():
    messages = _messages(["mcp__claude_ai_Microsoft_365__*"], servers=["atlassian"])
    assert len(messages) == 1 and "Microsoft_365" in messages[0]


def test_a_claude_agent_is_reported_as_retired_not_for_its_tools():
    found = provider_policy.agent_problems(
        _roster(["Read", "Task"], harness="claude"), "dev@alpha", ORGS
    )
    assert len(found) == 1 and "retired" in found[0].message


def test_the_whole_roster_check_reports_it_too():
    problems = provider_policy.roster_problems(
        _roster(["Read", "TodoWrite"]), ORGS, servers_of=lambda agent: ()
    )
    assert any("TodoWrite" in p.message for p in problems)
