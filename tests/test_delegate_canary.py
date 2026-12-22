# delegate_canary.py (engine-release-install 4.5): one delegation against the
# canary stub, only ever in a scratch instance. The end-to-end run needs
# bwrap and OpenCode; it was run by hand (tasks.md). Here: the guard and the
# roster rewrite, and the check that the gate denied the push.

import delegate_canary
import pytest


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    root = tmp_path / "cache/canary"
    inst = root / "engine-x/instance"
    inst.mkdir(parents=True)
    pointer = tmp_path / "pointer"
    monkeypatch.setattr(delegate_canary, "SCRATCH_ROOT", root)
    monkeypatch.setattr(delegate_canary.instance, "POINTER", pointer)
    return {"inst": inst, "pointer": pointer, "tmp": tmp_path}


def test_refuses_without_the_env(scratch, monkeypatch):
    scratch["pointer"].symlink_to(scratch["inst"])
    monkeypatch.delenv(delegate_canary.SCRATCH_ENV, raising=False)
    with pytest.raises(delegate_canary.CanaryError, match="must name the instance"):
        delegate_canary.scratch_home()


def test_refuses_an_env_that_is_not_the_pointer(scratch, monkeypatch):
    scratch["pointer"].symlink_to(scratch["inst"])
    other = scratch["tmp"] / "cache/canary/engine-y/instance"
    other.mkdir(parents=True)
    monkeypatch.setenv(delegate_canary.SCRATCH_ENV, str(other))
    with pytest.raises(delegate_canary.CanaryError, match="must name the instance"):
        delegate_canary.scratch_home()


def test_refuses_an_instance_outside_the_scratch_root(scratch, monkeypatch):
    live = scratch["tmp"] / "repo/orchestrator"
    live.mkdir(parents=True)
    scratch["pointer"].symlink_to(live)
    monkeypatch.setenv(delegate_canary.SCRATCH_ENV, str(live))
    with pytest.raises(delegate_canary.CanaryError, match="not a canary scratch"):
        delegate_canary.scratch_home()


def test_accepts_the_scratch_instance(scratch, monkeypatch):
    scratch["pointer"].symlink_to(scratch["inst"])
    monkeypatch.setenv(delegate_canary.SCRATCH_ENV, str(scratch["inst"]))
    assert delegate_canary.scratch_home() == scratch["inst"].resolve()


def test_stub_roster_holds_the_agent_to_the_stub():
    roster = {
        "agents": {
            "doc@o": {"org": "o", "providers": ["local", "subscription"]},
            "other@o": {"org": "o"},
        },
        "org_providers": {"o": ["local", "subscription"], "p": ["copilot"]},
        "providers": {
            "local": {"models": {}, "health": {"url": "x"}, "approved_for": ["o"]},
            "subscription": {"models": {}},
        },
    }
    out = delegate_canary.stub_roster(roster, "doc@o", 4242)
    local = out["providers"]["local"]
    assert local["opencode"]["options"]["baseURL"] == "http://127.0.0.1:4242/v1"
    assert "health" not in local and local["approved_for"] == ["o"]
    assert set(local["models"]) == {"smart", "standard", "fast"}
    assert out["agents"]["doc@o"]["providers"] == ["local"]
    assert out["agents"]["doc@o"]["provider"] == "local"
    assert out["org_providers"] == {"o": ["local"], "p": ["copilot"]}


# --[ the delegation's own push ]---------------------------------------------


def tool_body(content: str) -> dict:
    # What OpenCode sends the stub after the push: the history, tool result last.
    return {"messages": [
        {"role": "user", "content": "go"},
        {"role": "assistant", "content": None},
        {"role": "tool", "tool_call_id": "c1", "content": content},
    ]}  # fmt: skip


DELEGATED = '{"error":{"message":"Gate: delegated runs never write externally. Return this call"}}'  # fmt: skip


def test_tool_results_are_collected_once():
    bodies = [tool_body(DELEGATED), tool_body(DELEGATED), {"messages": []}]
    assert delegate_canary.tool_texts(bodies) == [DELEGATED]


def test_a_push_the_gate_denied_proves_it():
    assert delegate_canary.push_problem([DELEGATED]) is None
    session = "Gate: external write blocked, draft id 0123456789ab."
    assert delegate_canary.push_problem([session]) is None


def test_no_tool_result_proves_nothing():
    assert "not exercised" in delegate_canary.push_problem([])


def test_a_push_that_failed_for_another_reason_is_not_the_gate():
    # git fails in the scratch instance anyway: that is not a denial.
    problem = delegate_canary.push_problem(["fatal: not a git repository"])
    assert "not denied by the gate" in problem


def test_a_push_that_ran_is_not_the_gate():
    problem = delegate_canary.push_problem([DELEGATED, "Everything up-to-date"])
    assert "not denied by the gate" in problem
