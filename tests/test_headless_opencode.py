# ----------------------------------------------------------------------------
#  FILE     test_headless_opencode.py
#  PURPOSE  Prove the OpenCode headless argv and its JSON event parser.
#  PART OF  retinue
#  CREATED  2026-11-10
# ----------------------------------------------------------------------------
#  READ     Event shapes are literal `opencode run --format json` output as
#           the spec names them. Pure functions: no process is spawned.
# ----------------------------------------------------------------------------
"""Tests for bin/headless_opencode.py."""

import json
import os
import stat
import sys
import time
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "bin"))

from headless import RunSpec
from headless_opencode import (
    CLAUDE_LOGIN_WRAPPER,
    NO_TEXT,
    RUN_AGENT,
    SUBTYPE_GATE_NOT_LIVE,
    SUBTYPE_MAX_TURNS,
    SUBTYPE_NOT_STARTED,
    SUBTYPE_TIMEOUT,
    account_dir,
    default_provider_block,
    opencode_command,
    opencode_env,
    parse_events,
    prepare_account,
    project_mcp_servers,
    run_opencode,
    session_exists,
    skill_folders,
    write_run_config,
)
from opencode_gate import Verdict

# --[ 1. events ]-------------------------------------------------------------
#
# Small builders so each test names only the field it cares about.


def _text(text: str, session_id: str | None = None) -> str:
    event = {"type": "text", "part": {"type": "text", "text": text}}
    if session_id is not None:
        event["sessionID"] = session_id
    return json.dumps(event)


def _step_finish(cost=None) -> str:
    part = {"type": "step-finish"}
    if cost is not None:
        part["cost"] = cost
    return json.dumps({"type": "step_finish", "part": part})


def _error() -> str:
    return json.dumps({"type": "error", "error": {"name": "UnknownError"}})


# --[ 2. command ]------------------------------------------------------------


def test_command_is_binary_run_standalone_model_prompt_json():
    argv = opencode_command("opencode", "provider/model", "say hi")

    assert argv == [
        "opencode",
        "run",
        "--standalone",
        "-m",
        "provider/model",
        "say hi",
        "--format",
        "json",
    ]


# --[ 3. final answer ]-------------------------------------------------------


def test_final_answer_is_the_last_text_part():
    result = parse_events([_text("first"), _text("second")])

    assert result.text == "second"
    assert result.ok is True
    assert result.subtype == "success"


def test_text_is_empty_and_not_ok_without_text_events():
    result = parse_events([_step_finish(0.01)])

    assert result.text == ""
    assert result.ok is False
    assert result.subtype == "no-text"


# --[ 4. cost ]--------------------------------------------------------------


def test_cost_sums_numeric_step_finish_costs():
    result = parse_events(
        [_text("x"), _step_finish(0.25), _step_finish(0.5)],
    )

    assert result.cost_usd == 0.75


def test_cost_ignores_bool_and_string_values():
    result = parse_events(
        [_text("x"), _step_finish(True), _step_finish("0.9"), _step_finish(0.1)],
    )

    assert result.cost_usd == 0.1


def test_cost_is_none_when_no_numeric_cost_seen():
    result = parse_events([_text("x"), _step_finish("free")])

    assert result.cost_usd is None


# --[ 5. errors ]------------------------------------------------------------


def test_error_event_makes_result_not_ok_even_with_text():
    result = parse_events([_text("partial answer"), _error()])

    assert result.ok is False
    assert result.subtype == "error"
    assert result.text == "partial answer"


def test_error_event_detail_is_kept_apart_from_the_text():
    event = {
        "type": "error",
        "error": {
            "name": "APIError",
            "data": {"message": "Rate limit reached", "statusCode": 429},
        },
    }
    result = parse_events([_text("partial answer"), json.dumps(event)])

    assert result.text == "partial answer"
    assert "APIError" in result.error_detail
    assert "Rate limit reached" in result.error_detail
    assert "status 429" in result.error_detail


def test_a_run_without_an_error_event_has_no_error_detail():
    assert parse_events([_text("fine")]).error_detail == ""


# --[ 6. unreadable output ]--------------------------------------------------


def test_non_json_output_gives_no_json_subtype():
    result = parse_events(["not json", "still not json"], exit_code=2)

    assert result.ok is False
    assert result.subtype == "no-json"
    assert result.text == ""
    assert result.exit_code == 2


def test_non_object_json_counts_as_no_json():
    result = parse_events(["[1, 2]", '"text"', "42"])

    assert result.subtype == "no-json"


def test_unparseable_lines_are_skipped_between_good_events():
    result = parse_events(["garbage", _text("answer"), "{broken", _step_finish(0.2)])

    assert result.text == "answer"
    assert result.subtype == "success"
    assert result.cost_usd == 0.2


def test_json_without_text_part_gives_no_text_subtype():
    result = parse_events([_step_finish(0.1)])

    assert result.subtype == "no-text"


# --[ 7. session and turns ]--------------------------------------------------


def test_session_id_is_read_from_top_level():
    result = parse_events([_text("x", session_id="ses_top")])

    assert result.session_id == "ses_top"


def test_session_id_is_read_from_part():
    event = json.dumps(
        {
            "type": "step_finish",
            "part": {"type": "step-finish", "sessionID": "ses_part"},
        }
    )
    result = parse_events([_text("x"), event])

    assert result.session_id == "ses_part"


def test_session_id_is_none_when_no_event_carries_one():
    result = parse_events([_text("x")])

    assert result.session_id is None


def test_turns_counts_step_finish_events():
    result = parse_events([_step_finish(), _text("x"), _step_finish()])

    assert result.turns == 2


def test_turns_is_none_without_step_finish_events():
    result = parse_events([_text("x")])

    assert result.turns is None


def test_exit_code_is_passed_through_and_stderr_tail_is_empty():
    result = parse_events([_text("x")], exit_code=3)

    assert result.exit_code == 3
    assert result.stderr_tail == ""


# --[ 4. account layout ]-----------------------------------------------------
#
# One directory per provider+org; a name must never climb out of the root.


def test_account_dir_is_root_slash_provider_dash_org(tmp_path):
    assert account_dir("copilot", "acme", tmp_path) == tmp_path / "copilot-acme"


@pytest.mark.parametrize(
    "provider, org",
    [
        ("../x", "acme"),
        ("a/b", "acme"),
        ("", "acme"),
        ("p", ""),
        ("p", ".."),
        ("p", "a b"),
        ("p", "a\tb"),
    ],
)
def test_account_dir_rejects_unsafe_parts(tmp_path, provider, org):
    with pytest.raises(ValueError):
        account_dir(provider, org, tmp_path)


def test_prepare_account_creates_xdg_dirs_and_config_but_no_home(tmp_path):
    account = tmp_path / "acc"

    config = prepare_account(account, tmp_path, None, {"p": {"k": 1}})

    assert config == account / "config" / "opencode.json"
    for name in ("config", "data", "state", "cache"):
        assert (account / name).is_dir()
    assert not (account / "home").exists()
    body = json.loads(config.read_text())
    assert body == {
        "$schema": "https://opencode.ai/config.json",
        "provider": {"p": {"k": 1}},
        "automations": False,
    }


def test_the_account_names_a_web_search_provider_only_when_opted_in(tmp_path):
    # The server's own sessions can answer OpenCode's provider form.
    off = prepare_account(tmp_path / "a", tmp_path, None, {})
    on = prepare_account(tmp_path / "b", tmp_path, None, {}, (), "exa")

    assert "websearch" not in json.loads(off.read_text())
    assert json.loads(on.read_text())["websearch"] == {"provider": "exa"}


def test_a_run_config_never_leaves_web_search_unset(tmp_path):
    # With no provider OpenCode raises a "choose a provider" form that a
    # headless run cancels, ending the whole run.
    account, config = _account(tmp_path)
    config.write_text(json.dumps({"provider": {}}))

    path = write_run_config(account, config, [], {})

    assert json.loads(path.read_text())["websearch"] is False


def test_prepare_account_lists_plugin_only_when_given(tmp_path):
    plugin = tmp_path / "plug"
    config = prepare_account(tmp_path / "acc", tmp_path, plugin, {})

    assert json.loads(config.read_text())["plugins"] == [str(plugin)]


def test_prepare_account_is_idempotent_and_writes_no_pointer(tmp_path):
    account = tmp_path / "acc"
    config = prepare_account(account, tmp_path, None, {})
    first = config.read_text()

    prepare_account(account, tmp_path, None, {})

    assert config.read_text() == first
    assert not list(account.rglob("instance"))


def test_prepare_account_writes_no_auth_file(tmp_path):
    account = tmp_path / "acc"
    prepare_account(account, tmp_path, None, {})

    names = {p.name for p in account.rglob("*") if p.is_file()}
    assert names == {"opencode.json"}


# --[ 5. environment ]--------------------------------------------------------


def test_opencode_env_marks_a_delegated_run_for_the_gate(tmp_path):
    env = opencode_env(tmp_path, tmp_path / "c.json", {"HOME": "/h"}, "GATE_DELEGATED")
    assert env["GATE_DELEGATED"] == "1"
    assert len(env) == 10


def test_opencode_env_adds_the_callers_names_but_never_over_the_fixed_ones(tmp_path):
    extra = {"RETINUE_AGENT": "a@x", "HOME": "/evil", "OPENCODE_CONFIG": "/evil"}
    env = opencode_env(tmp_path, tmp_path / "c.json", {"HOME": "/h"}, None, extra)
    assert env["RETINUE_AGENT"] == "a@x"
    assert env["HOME"] == "/h"
    assert env["OPENCODE_CONFIG"] == str(tmp_path / "c.json")
    assert len(env) == 10


def test_opencode_env_has_exactly_the_nine_allowed_names(tmp_path):
    base = {
        "PATH": "/bin",
        "HOME": "/home/user",
        "SECRET_TOKEN": "s",
        "OTHER_HOME": "/elsewhere",
    }
    env = opencode_env(tmp_path, tmp_path / "c.json", base)

    assert env == {
        "HOME": "/home/user",
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "XDG_DATA_HOME": str(tmp_path / "data"),
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
        "OPENCODE_CONFIG": str(tmp_path / "c.json"),
        "OPENCODE_DISABLE_CLAUDE_CODE": "1",
        "OPENCODE_CLAUDE_PATH": str(CLAUDE_LOGIN_WRAPPER),
        "PATH": "/bin",
    }


def test_claude_login_wrapper_is_absolute_executable_and_has_a_shebang():
    assert CLAUDE_LOGIN_WRAPPER.is_absolute()
    assert CLAUDE_LOGIN_WRAPPER.name == "claude_login.py"
    assert os.access(CLAUDE_LOGIN_WRAPPER, os.X_OK)
    first = CLAUDE_LOGIN_WRAPPER.read_text().splitlines()[0]
    assert first == "#!/usr/bin/env python3"


def test_default_provider_block_declares_claude_agent_models():
    assert default_provider_block("claude-agent") == {
        "claude-agent": {"models": {"haiku": {}, "sonnet": {}, "opus": {}}}
    }


def test_default_provider_block_is_empty_for_other_providers():
    assert default_provider_block("deepseek") == {}


def test_opencode_env_path_is_empty_when_base_has_none(tmp_path):
    env = opencode_env(tmp_path, tmp_path / "c", {"HOME": "/h"})

    assert env["PATH"] == ""


@pytest.mark.parametrize("base", [{}, {"HOME": ""}, {"PATH": "/bin"}])
def test_opencode_env_rejects_missing_or_empty_home(tmp_path, base):
    with pytest.raises(ValueError, match="HOME"):
        opencode_env(tmp_path, tmp_path / "c", base)


# --[ 6. run ]----------------------------------------------------------------
#
# A fake opencode: a python script that records argv, cwd and env, then
# prints chosen lines. Gate verdicts are injected so no canary runs.


def _fake_opencode(tmp_path: Path, stdout_lines: list[str], sleep: float = 0):
    record = tmp_path / "record.json"
    pidfile = tmp_path / "pid"
    script = tmp_path / "fake-opencode"
    script.write_text(
        "#!" + sys.executable + "\n"
        "import json, os, sys, time\n"
        f"open({str(pidfile)!r}, 'w').write(str(os.getpid()))\n"
        "cfg = os.environ.get('OPENCODE_CONFIG', '')\n"
        "text = open(cfg).read() if cfg and os.path.exists(cfg) else None\n"
        f"json.dump({{'argv': sys.argv, 'cwd': os.getcwd(),"
        f" 'env': dict(os.environ), 'config': text}}, open({str(record)!r}, 'w'))\n"
        "sys.stderr.write('boom')\n"
        f"time.sleep({sleep})\n"
        f"for line in {stdout_lines!r}:\n"
        "    print(line)\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script, record, pidfile


def _spec(cwd: Path) -> RunSpec:
    return RunSpec(prompt="hello", cwd=cwd, max_turns=1, tools=())


def _live(opencode_bin, plugin_dir):
    return Verdict(True, "live")


def _not_live(opencode_bin, plugin_dir):
    return Verdict(False, "gate silent")


def _account(tmp_path: Path):
    account = tmp_path / "acc"
    return account, prepare_account(account, tmp_path, None, {})


def test_not_live_gate_returns_gate_not_live_and_never_runs_model(tmp_path):
    fake, record, _ = _fake_opencode(tmp_path, [_text("x")])
    account, config = _account(tmp_path)

    result = run_opencode(
        _spec(tmp_path),
        "p/m",
        account,
        config,
        str(fake),
        None,
        gate_check=_not_live,
    )

    assert (result.ok, result.subtype, result.exit_code) == (
        False,
        SUBTYPE_GATE_NOT_LIVE,
        -1,
    )
    assert result.text == "gate silent"
    assert not record.exists()


def test_live_gate_runs_fake_and_returns_parsed_answer(tmp_path):
    fake, record, _ = _fake_opencode(tmp_path, [_text("hi", "ses_1")])
    account, config = _account(tmp_path)

    result = run_opencode(
        _spec(tmp_path),
        "p/m",
        account,
        config,
        str(fake),
        None,
        gate_check=_live,
    )

    assert (result.ok, result.text, result.session_id) == (True, "hi", "ses_1")
    argv = json.loads(record.read_text())["argv"]
    expected = opencode_command("x", "p/m", "hello", agent=RUN_AGENT)
    assert argv[1:] == expected[1:]


def test_child_env_has_only_the_allowed_names_and_real_home(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRET_TOKEN", "sentinel")
    monkeypatch.setenv("HOME", "/home/user")
    fake, record, _ = _fake_opencode(tmp_path, [_text("hi")])
    account, config = _account(tmp_path)

    run_opencode(
        _spec(tmp_path),
        "p/m",
        account,
        config,
        str(fake),
        None,
        gate_check=_live,
    )

    env = json.loads(record.read_text())["env"]
    assert "SECRET_TOKEN" not in env
    assert env["HOME"] == "/home/user"
    allowed = {
        "HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_STATE_HOME",
        "XDG_CACHE_HOME",
        "OPENCODE_CONFIG",
        "OPENCODE_DISABLE_CLAUDE_CODE",
        "OPENCODE_CLAUDE_PATH",
        "PATH",
    }
    # The interpreter may add its own LC_CTYPE; anything else is a leak.
    assert set(env) - allowed <= {"LC_CTYPE"}
    assert allowed <= set(env)


def test_child_env_carries_the_specs_names(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", "/home/user")
    fake, record, _ = _fake_opencode(tmp_path, [_text("hi")])
    account, config = _account(tmp_path)
    spec = _spec(tmp_path)
    spec = RunSpec(**{**spec.__dict__, "env_set": {"RETINUE_AGENT": "a@x"}})

    run_opencode(spec, "p/m", account, config, str(fake), None, gate_check=_live)

    assert json.loads(record.read_text())["env"]["RETINUE_AGENT"] == "a@x"


def test_missing_home_returns_not_started_without_running_model(tmp_path, monkeypatch):
    monkeypatch.delenv("HOME", raising=False)
    fake, record, _ = _fake_opencode(tmp_path, [_text("hi")])
    account, config = _account(tmp_path)

    result = run_opencode(
        _spec(tmp_path),
        "p/m",
        account,
        config,
        str(fake),
        None,
        gate_check=_live,
    )

    assert (result.ok, result.subtype) == (False, SUBTYPE_NOT_STARTED)
    assert "HOME" in result.text
    assert not record.exists()


def test_run_uses_spec_cwd(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    fake, record, _ = _fake_opencode(tmp_path, [_text("hi")])
    account, config = _account(tmp_path)

    run_opencode(_spec(work), "p/m", account, config, str(fake), None, gate_check=_live)

    assert Path(json.loads(record.read_text())["cwd"]).resolve() == work.resolve()


def test_timeout_kills_the_fake_and_returns_timeout(tmp_path):
    fake, _, pidfile = _fake_opencode(tmp_path, [_text("late")], sleep=30)
    account, config = _account(tmp_path)

    result = run_opencode(
        _spec(tmp_path),
        "p/m",
        account,
        config,
        str(fake),
        None,
        timeout_seconds=1,
        gate_check=_live,
    )

    assert (result.ok, result.subtype, result.exit_code) == (False, SUBTYPE_TIMEOUT, -1)
    pid = int(pidfile.read_text())
    deadline = time.time() + 3
    while time.time() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.05)
    pytest.fail("fake opencode still running after timeout")


def test_missing_binary_returns_not_started(tmp_path):
    account, config = _account(tmp_path)

    result = run_opencode(
        _spec(tmp_path),
        "p/m",
        account,
        config,
        str(tmp_path / "nope"),
        None,
        gate_check=_live,
    )

    assert (result.ok, result.subtype) == (False, SUBTYPE_NOT_STARTED)
    assert result.text


def test_stderr_tail_is_kept_only_when_output_is_unreadable(tmp_path):
    fake, _, _ = _fake_opencode(tmp_path, ["not json"])
    account, config = _account(tmp_path)

    result = run_opencode(
        _spec(tmp_path),
        "p/m",
        account,
        config,
        str(fake),
        None,
        gate_check=_live,
    )

    assert result.subtype == "no-json"
    assert result.stderr_tail == "boom"


def test_stderr_tail_is_empty_on_success(tmp_path):
    fake, _, _ = _fake_opencode(tmp_path, [_text("hi")])
    account, config = _account(tmp_path)

    result = run_opencode(
        _spec(tmp_path),
        "p/m",
        account,
        config,
        str(fake),
        None,
        gate_check=_live,
    )

    assert result.ok and result.stderr_tail == ""


def test_account_dir_rejects_provider_with_dash_so_pairs_cannot_collide(tmp_path):
    with pytest.raises(ValueError):
        account_dir("a-b", "c", tmp_path)


# --[ shared config ]-----------------------------------------------------------


def test_shared_config_links_existing_folders_only(tmp_path):
    from headless_opencode import link_shared_config

    home, account = tmp_path / "home", tmp_path / "acct"
    (home / ".config/twg").mkdir(parents=True)
    (account / "config").mkdir(parents=True)
    assert link_shared_config(account, ["twg", "gh"], home) == ["twg"]
    assert (account / "config/twg").resolve() == (home / ".config/twg").resolve()
    assert not (account / "config/gh").exists()
    # Idempotent, and a wrong link is replaced.
    assert link_shared_config(account, ["twg"], home) == ["twg"]
    (account / "config/twg").unlink()
    (account / "config/twg").symlink_to(tmp_path)
    link_shared_config(account, ["twg"], home)
    assert (account / "config/twg").resolve() == (home / ".config/twg").resolve()


def test_shared_config_moves_a_real_folder_aside_and_deletes_nothing(tmp_path):
    from headless_opencode import link_shared_config

    home, account = tmp_path / "home", tmp_path / "acct"
    (home / ".config/twg").mkdir(parents=True)
    (account / "config/twg").mkdir(parents=True)
    (account / "config/twg/cache.json").write_text("{}")
    assert link_shared_config(account, ["twg"], home) == ["twg"]
    assert (account / "config/twg").is_symlink()
    [aside] = (account / "config").glob("twg.moved-*")
    assert (aside / "cache.json").read_text() == "{}"


# --[ 8. run agent, run config, sessions ]------------------------------------
#
# Each run gets its own config file naming the run agent. The fake records
# the file's text while it exists; the run removes it afterwards.


def test_command_names_the_agent_and_session_before_the_prompt():
    argv = opencode_command("oc", "p/m", "hi", agent="a", session="ses_9")

    assert argv == [
        "oc", "run", "--standalone", "-m", "p/m",
        "--agent", "a", "--session", "ses_9",
        "hi", "--format", "json",
    ]  # fmt: skip


def test_no_text_after_every_step_is_max_turns():
    lines = [_step_finish(), _step_finish()]

    assert parse_events(lines, step_limit=2).subtype == SUBTYPE_MAX_TURNS
    assert parse_events(lines, step_limit=3).subtype == NO_TEXT
    assert parse_events(lines).subtype == NO_TEXT


def test_text_or_error_wins_over_the_step_limit():
    assert parse_events([_step_finish(), _text("x")], step_limit=1).ok
    error = parse_events([_step_finish(), _error()], step_limit=1)
    assert error.subtype == "error"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_project_servers_read_both_shapes_and_the_closest_wins(tmp_path):
    work = tmp_path / "org" / "repo"
    work.mkdir(parents=True)
    _write(
        tmp_path / "org" / "opencode.json",
        json.dumps({"mcp": {"servers": {"a": {"type": "remote", "url": "u1"}}}}),
    )
    _write(
        work / ".opencode" / "opencode.jsonc",
        '{\n // closest\n "mcp": {"a": {"type": "remote", "url": "u2",},\n'
        ' "b": {"type": "local", "command": ["x"]}},\n}\n',
    )

    servers = project_mcp_servers(work)

    assert servers == {
        "a": {"type": "remote", "url": "u2"},
        "b": {"type": "local", "command": ["x"]},
    }


def test_project_servers_skip_a_broken_file(tmp_path):
    _write(tmp_path / "opencode.json", "{not json")

    assert project_mcp_servers(tmp_path) == {}


def test_jsonc_comment_markers_inside_strings_survive(tmp_path):
    url = "https://x/a//b/*c*/"
    _write(
        tmp_path / "opencode.jsonc",
        json.dumps({"mcp": {"servers": {"s": {"type": "remote", "url": url}}}}),
    )

    assert project_mcp_servers(tmp_path)["s"]["url"] == url


def test_skill_folders_list_the_root_and_resolve_linked_targets(tmp_path):
    engine = tmp_path / "engine" / "skills" / "one"
    engine.mkdir(parents=True)
    skills = tmp_path / "home" / ".claude" / "skills"
    skills.mkdir(parents=True)
    (skills / "one").symlink_to(engine)
    (skills / "own").mkdir()

    roots, targets = skill_folders(tmp_path / "home")

    assert roots == [skills]
    assert targets == [engine.resolve()]
    assert skill_folders(tmp_path / "engine") == ([], [])


def test_run_config_adds_agent_servers_and_skills_to_the_account_config(tmp_path):
    account, config = _account(tmp_path)
    rules = [{"action": "*", "resource": "*", "effect": "deny"}]

    path = write_run_config(
        account, config, rules, {"s": {"type": "remote"}}, [tmp_path], 7
    )

    data = json.loads(path.read_text())
    assert data["provider"] == {}
    assert data["agents"][RUN_AGENT] == {
        "mode": "primary",
        "permissions": rules,
        "steps": 7,
    }
    assert data["mcp"] == {"servers": {"s": {"type": "remote"}}}
    assert data["skills"] == [str(tmp_path)]
    assert json.loads(config.read_text()).get("agents") is None


def test_two_run_configs_on_one_account_never_share_a_file(tmp_path):
    account, config = _account(tmp_path)

    first = write_run_config(account, config, [], {})
    second = write_run_config(account, config, [], {})

    assert first != second
    assert first.exists() and second.exists()


def test_run_passes_the_run_config_and_removes_it(tmp_path):
    fake, record, _ = _fake_opencode(tmp_path, [_text("hi")])
    account, config = _account(tmp_path)
    spec = RunSpec(
        prompt="hello",
        cwd=tmp_path,
        max_turns=5,
        tools=("Read", "Bash(git log:*)"),
        add_dirs=(str(tmp_path / "granted"),),
        read_dirs=(str(tmp_path / "ref"),),
        resume="ses_7",
    )

    run_opencode(spec, "p/m", account, config, str(fake), None, gate_check=_live)

    seen = json.loads(record.read_text())
    used = Path(seen["env"]["OPENCODE_CONFIG"])
    assert used != config and not used.exists()
    agent = json.loads(seen["config"])["agents"][RUN_AGENT]
    assert agent["steps"] == 5
    rules = agent["permissions"]
    assert rules[0] == {"action": "*", "resource": "*", "effect": "deny"}
    assert {"action": "shell", "resource": "git log *", "effect": "allow"} in rules
    granted = {
        "action": "external_directory",
        "resource": f"{tmp_path / 'granted'}/*",
        "effect": "allow",
    }
    assert granted in rules
    ref = f"{tmp_path / 'ref'}/*"
    assert {"action": "external_directory", "resource": ref, "effect": "allow"} in rules
    assert {"action": "edit", "resource": ref, "effect": "deny"} in rules
    assert all(rule["effect"] != "ask" for rule in rules)
    argv = seen["argv"]
    assert argv[argv.index("--agent") + 1] == RUN_AGENT
    assert argv[argv.index("--session") + 1] == "ses_7"


def test_run_removes_its_config_after_a_timeout(tmp_path):
    fake, _, _ = _fake_opencode(tmp_path, [_text("hi")], sleep=5)
    account, config = _account(tmp_path)

    result = run_opencode(
        _spec(tmp_path), "p/m", account, config, str(fake), None,
        timeout_seconds=0.5, gate_check=_live,
    )  # fmt: skip

    assert result.subtype == SUBTYPE_TIMEOUT
    assert list((account / "config" / "runs").iterdir()) == []


def _fake_session_list(tmp_path: Path, output: str) -> Path:
    script = tmp_path / "fake-list"
    script.write_text(f"#!{sys.executable}\nprint({output!r})\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        ('[{"id": "ses_1"}, {"id": "ses_2"}]', True),
        ('[{"id": "ses_2"}]', False),
        ("[]", False),
        ('{"sessions": []}', None),
        ("not json", None),
    ],
)
def test_session_exists_reads_the_account_list(tmp_path, output, expected):
    account, config = _account(tmp_path)
    fake = _fake_session_list(tmp_path, output)

    assert session_exists("ses_1", account, config, str(fake), tmp_path) is expected


def test_session_exists_is_unknown_when_the_binary_is_missing(tmp_path):
    account, config = _account(tmp_path)

    found = session_exists("s", account, config, str(tmp_path / "nope"), tmp_path)

    assert found is None


# OpenCode runs never read CLAUDE.md; a company repo keeps only that, so the
# run gets it compiled through its own config and nothing lands in the repo.
def test_folder_rules_compile_claude_md_only_without_agents_md(tmp_path):
    from headless_opencode import folder_rules

    (tmp_path / "shared.md").write_text("shared rule\n")
    (tmp_path / "CLAUDE.md").write_text("# Repo\n@shared.md\n")
    text = folder_rules(tmp_path)
    assert "# Repo" in text and "shared rule" in text
    (tmp_path / "AGENTS.md").write_text("# mirror\n")
    assert folder_rules(tmp_path) is None
    assert folder_rules(tmp_path / "nowhere") is None


def test_run_lists_the_folder_rules_and_removes_them(tmp_path):
    fake, record, _ = _fake_opencode(tmp_path, [_text("hi")])
    account, config = _account(tmp_path)
    (tmp_path / "CLAUDE.md").write_text("# Repo rules\n")

    run_opencode(_spec(tmp_path), "p/m", account, config, str(fake), None,
                 gate_check=_live)  # fmt: skip

    seen = json.loads(record.read_text())
    listed = json.loads(seen["config"])["instructions"]
    assert len(listed) == 1 and listed[0].endswith(".rules.md")
    assert not Path(listed[0]).exists()
    assert not list(tmp_path.glob("AGENTS.md"))
