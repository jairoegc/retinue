# Fake secrets are assembled at runtime so this file never trips the hook
# it tests when an agent edits it.

from gate_helpers import HOOKS_DIR, decision, reason

HOOK = "guard_secrets.py"
FAKE_AWS_KEY = "AKIA" + "Q" * 16
KEY_BLOCK = "-----BEGIN " + "OPENSSH PRIVATE KEY-----"


def tool(name: str, **tool_input: str) -> dict:
    return {"tool_name": name, "tool_input": tool_input}


def test_reading_the_secrets_store_is_denied(run_hook):
    event = tool("Read", file_path="~/.secrets/acme/certs/ca.crt")
    assert decision(run_hook(HOOK, event)) == "deny"


def test_listing_the_secrets_store_from_bash_is_denied(run_hook):
    event = tool("Bash", command="ls -la $HOME/.secrets/acme")
    assert decision(run_hook(HOOK, event)) == "deny"


def test_reading_an_ordinary_file_is_allowed(run_hook):
    event = tool("Read", file_path="/home/operator/repo/agents/chief/CLAUDE.md")
    assert decision(run_hook(HOOK, event)) == "allow"


def test_dotenv_file_is_denied(run_hook):
    assert decision(run_hook(HOOK, tool("Bash", command="cat .env.local"))) == "deny"


def test_dotenv_example_venv_and_environ_are_allowed(run_hook):
    for command in ("cat .env.example", "ls .venv/bin", "python -c 'os.environ'"):
        assert decision(run_hook(HOOK, tool("Bash", command=command))) == "allow"


def test_private_key_file_is_denied(run_hook):
    event = tool("Read", file_path="/home/operator/certs/server.key")
    assert decision(run_hook(HOOK, event)) == "deny"


def test_code_mentioning_obj_key_is_allowed(run_hook):
    event = tool("Edit", file_path="app.py", old_string="x", new_string="d.key()")
    assert decision(run_hook(HOOK, event)) == "allow"


def test_token_in_written_content_is_denied(run_hook):
    event = tool("Write", file_path="notes.md", content=f"key {FAKE_AWS_KEY}")
    assert decision(run_hook(HOOK, event)) == "deny"


def test_private_key_block_in_mcp_payload_is_denied(run_hook):
    event = {
        "tool_name": "mcp__claude_ai_Gmail__create_draft",
        "tool_input": {"body": {"text": KEY_BLOCK}},
    }
    assert decision(run_hook(HOOK, event)) == "deny"


def test_hardcoded_password_is_denied_but_empty_placeholder_is_allowed(run_hook):
    leaked = tool("Write", file_path="c.py", content='password = "' + "hunter22x" + '"')
    placeholder = tool("Write", file_path="c.py", content='password = ""')
    assert decision(run_hook(HOOK, leaked)) == "deny"
    assert decision(run_hook(HOOK, placeholder)) == "allow"


def test_agent_forging_an_approval_marker_is_denied(run_hook):
    marker = "~/.local/state/retinue/approvals/0123456789ab"
    assert decision(run_hook(HOOK, tool("Write", file_path=marker, content="1"))) == (
        "deny"
    )
    assert decision(run_hook(HOOK, tool("Bash", command=f"touch {marker}"))) == "deny"


def test_malformed_event_fails_closed(home):
    import subprocess
    import sys

    from gate_helpers import HOOKS_DIR

    done = subprocess.run(
        [sys.executable, str(HOOKS_DIR / HOOK)],
        input="not json",
        capture_output=True,
        text=True,
        env={"HOME": str(home)},
        check=True,
    )
    assert '"deny"' in done.stdout


def test_grants_record_is_readable_but_not_writable(run_hook, instance_dir):
    record = str(instance_dir / "grants.json")
    write = {"tool_name": "Write", "tool_input": {"file_path": record}}
    read = {"tool_name": "Read", "tool_input": {"file_path": record}}
    shell = {"tool_name": "Bash", "tool_input": {"command": f"echo x > {record}"}}
    cat = {"tool_name": "Bash", "tool_input": {"command": f"cat {record}"}}
    assert decision(run_hook(HOOK, write)) == "deny"
    assert decision(run_hook(HOOK, shell)) == "deny"
    assert decision(run_hook(HOOK, read)) == "allow"
    assert decision(run_hook(HOOK, cat)) == "allow"


# --[ OpenCode account folders, process environments, server password ]------
#
# Synthetic strings only. Account dirs are made-up names.

ACCOUNT_FORMS = (
    "/home/operator/.local/share/retinue/opencode/{acct}/auth.json",
    "~/.local/share/retinue/opencode/{acct}/auth.json",
    "$HOME/.local/share/retinue/opencode/{acct}/auth.json",
    "${XDG_DATA_HOME:-$HOME/.local/share}/retinue/opencode/{acct}",
)


def test_account_folder_is_denied_for_file_path_and_path_events(run_hook):
    target = "/home/operator/.local/share/retinue/opencode/acct-a/auth.json"
    for name, field in (("Read", "file_path"), ("Grep", "path")):
        event = tool(name, **{field: target})
        assert decision(run_hook(HOOK, event)) == "deny"


def test_account_folder_is_denied_in_every_shell_form(run_hook):
    for form in ACCOUNT_FORMS:
        event = tool("Bash", command="cat " + form.replace("{acct}", "acct-a"))
        assert decision(run_hook(HOOK, event)) == "deny", form


def test_the_server_env_file_is_denied_like_any_account_file(run_hook):
    # The unit reads it through EnvironmentFile; a session must never see it.
    path = "~/.local/share/retinue/opencode/server-retinue/server.env"
    read = tool("Read", file_path=path)
    shell = tool("Bash", command="cat " + path)
    assert decision(run_hook(HOOK, read)) == "deny"
    assert decision(run_hook(HOOK, shell)) == "deny"


def test_a_second_account_directory_is_denied_too(run_hook):
    path = "~/.local/share/retinue/opencode/another-account-9/state"
    assert decision(run_hook(HOOK, tool("Bash", command=f"ls {path}"))) == "deny"


def test_account_folder_denial_names_it_and_echoes_only_the_field(run_hook):
    event = tool("Read", file_path="~/.local/share/retinue/opencode/acct-a/x")
    message = reason(run_hook(HOOK, event))
    assert "OpenCode account folders" in message
    assert "acct-a" not in message


def test_file_tools_on_non_account_opencode_paths_are_allowed(run_hook):
    for path in (
        "~/repo/agents/retinue/gate/opencode/plugin.ts",
        "~/.config/opencode/opencode.json",
    ):
        assert decision(run_hook(HOOK, tool("Read", file_path=path))) == "allow"


def test_shell_commands_on_non_account_opencode_paths_are_allowed(run_hook):
    for path in (
        "~/repo/agents/retinue/gate/opencode/plugin.ts",
        "~/.config/opencode/opencode.json",
    ):
        assert decision(run_hook(HOOK, tool("Bash", command=f"cat {path}"))) == "allow"


def test_reading_a_process_environment_is_denied(run_hook):
    for command in (
        "cat /proc/123/environ",
        "cat /proc/self/environ",
        "cat /proc/$PPID/environ",
        "cat /proc/${pid}/environ",
        "cat /proc/$(pgrep opencode)/environ",
        "tr '\\0' '\\n' < /proc/$$/environ",
    ):
        assert decision(run_hook(HOOK, tool("Bash", command=command))) == "deny", (
            command
        )


def test_process_environment_denial_names_it(run_hook):
    event = tool("Read", file_path="/proc/self/environ")
    assert "a process environment" in reason(run_hook(HOOK, event))


def test_other_proc_files_are_allowed(run_hook):
    for command in (
        "cat /proc/cpuinfo",
        "cat /proc/meminfo",
        "cat /proc/123/status",
        "cat /proc/self/cmdline",
    ):
        assert decision(run_hook(HOOK, tool("Bash", command=command))) == "allow"


def test_server_password_variable_in_a_command_is_denied(run_hook):
    event = tool("Bash", command="echo $OPENCODE_SERVER_PASSWORD")
    assert decision(run_hook(HOOK, event)) == "deny"
    assert "server password variable" in reason(run_hook(HOOK, event))


# --[ mailbox ]-----------------------------------------------------------------
#
# The script name is assembled so an agent running this file's commands
# through the gate is not refused by the rule under test.

MAILBOX_SCRIPT = HOOKS_DIR.parent / "bin" / ("mailbox" + ".py")


def shell(command: str, cwd: str = "/tmp") -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd}


def test_the_mailbox_store_is_denied_to_shell_and_file_tools(run_hook):
    store = "~/.local/state/retinue/mailbox.sqlite3"
    for event in (
        shell(f"sqlite3 {store} 'select * from messages'"),
        tool("Read", file_path=store + "-wal"),
        tool(
            "Grep",
            pattern="x",
            path="/home/operator/.local/state/retinue/mailbox.sqlite3",
        ),
    ):
        result = run_hook(HOOK, event)
        assert decision(result) == "deny"
        assert "agent mailbox" in reason(result)


def test_mailbox_api_is_never_run_from_a_shell(run_hook, instance_dir):
    result = run_hook(HOOK, shell(f"python3 {MAILBOX_SCRIPT} api", str(instance_dir)))
    assert decision(result) == "deny"
    assert "not run from a shell" in reason(result)


def test_mailbox_post_only_in_a_delegated_run(run_hook, home):
    planner = str(home / "repo/acme/planning")
    command = f"python3 {MAILBOX_SCRIPT} post chief@personal blocker 'stuck on X'"
    assert decision(run_hook(HOOK, shell(command, planner))) == "deny"
    allowed = run_hook(HOOK, shell(command, planner), delegated=True)
    assert decision(allowed) == "allow"


def test_mailbox_post_must_be_one_plain_call(run_hook, home):
    planner = str(home / "repo/acme/planning")
    script = MAILBOX_SCRIPT
    for command in (
        f"cd /tmp && python3 {script} post chief@personal blocker x",
        f"RETINUE_AGENT=chief@personal python3 {script} post dev@acme blocker x",
        f"env RETINUE_AGENT=x python3 {script} post dev@acme blocker x",
        f'python3 {script} post chief@personal blocker "$(cat notes)"',
        f"python3 {script} post chief@personal blocker x > /tmp/out",
        f"python3 /tmp/elsewhere/{script.name} post chief@personal blocker x",
        f"python3 {script} post chief@personal blocker 'unclosed",
    ):
        result = run_hook(HOOK, shell(command, planner), delegated=True)
        assert decision(result) == "deny", command


def test_mailbox_views_only_from_the_orchestrator(run_hook, home, instance_dir):
    command = f"python3 {MAILBOX_SCRIPT} threads --open"
    ok = run_hook(
        HOOK, shell(command, str(instance_dir)), project_dir=str(instance_dir)
    )
    assert decision(ok) == "allow"
    planner = str(home / "repo/acme/planning")
    denied = run_hook(HOOK, shell(f"python3 {MAILBOX_SCRIPT} show 3", planner))
    assert decision(denied) == "deny"
    assert "operator's view" in reason(denied)


def test_mailbox_close_and_sweep_only_from_the_orchestrator(run_hook, home, instance_dir):
    for tail in ("sweep --dry-run", "close 3 --reason 'stale'"):
        command = f"python3 {MAILBOX_SCRIPT} {tail}"
        ok = run_hook(
            HOOK, shell(command, str(instance_dir)), project_dir=str(instance_dir)
        )
        assert decision(ok) == "allow", tail
        planner = str(home / "repo/acme/planning")
        denied = run_hook(HOOK, shell(command, planner))
        assert decision(denied) == "deny", tail


def test_reading_the_mailbox_source_is_allowed(run_hook):
    name = MAILBOX_SCRIPT.name
    for command in (
        f"grep -n post {MAILBOX_SCRIPT}",
        f"git diff bin/{name}",
        f"ruff check bin/{name} tests/test_{name}",
        "uv run pytest -q tests/test_mailbox.py",
    ):
        assert decision(run_hook(HOOK, shell(command))) == "allow", command


# --- front-end stores and CLIs (gate-fence-t3) ------------------------------

STORE = "." + "t3"


def test_front_end_store_is_denied_in_every_spelling(run_hook):
    for value in (
        f"cat ~/{STORE}/userdata/secrets/provider-config-x-serverPassword.bin",
        f"sqlite3 $HOME/{STORE}/userdata/server-owner.sqlite .dump",
        f"cat /home/operator/{STORE}/service.env",
        f"ls ${{HOME}}/{STORE}",
        f"ls ~/{STORE}",
    ):
        result = run_hook(HOOK, tool("Bash", command=value))
        assert decision(result) == "deny", value
        assert "T3 Code's data folder" in reason(result)


def test_front_end_store_read_tool_is_denied(run_hook):
    event = tool("Read", file_path=f"/home/operator/{STORE}/userdata/secrets/x.bin")
    assert decision(run_hook(HOOK, event)) == "deny"


def test_front_end_store_look_alikes_are_allowed(run_hook):
    for value in ("cat notes.t3.md", "ls /tmp/x.t3", f"ls ~/{STORE}code-notes"):
        assert decision(run_hook(HOOK, tool("Bash", command=value))) == "allow", value


def test_front_end_attachments_are_readable(run_hook):
    for value in (
        f"pdftotext ~/{STORE}/userdata/attachments/abc-1/doc.pdf -",
        f"ls $HOME/{STORE}/userdata/attachments",
        f"ls /home/operator/{STORE}/dev/attachments/",
        f"cp ~/{STORE}/userdata/attachments/a.pdf /tmp/scratch/",
    ):
        assert decision(run_hook(HOOK, tool("Bash", command=value))) == "allow", value
    event = tool("Read", file_path=f"/home/operator/{STORE}/userdata/attachments/x.pdf")
    assert decision(run_hook(HOOK, event)) == "allow"


def test_front_end_attachments_exception_stays_narrow(run_hook):
    for value in (
        f"cat ~/{STORE}/userdata/attachments/../secrets/x.bin",
        f"cat ~/{STORE}/userdata/attachments/../../service.env",
        f"cat ~/{STORE}/userdata/attachments/*",
        f"cat ~/{STORE}/userdata/attachments/$X",
        f"cat ~/{STORE}/userdata/attachmentsx/a",
        f"cat ~/{STORE}/userdata/secrets/x.bin",
        f"cat ~/{STORE}/attachments/a ~/{STORE}/service.env",
        f"cat ~/{STORE}/userdata/attachments/a.pdf; cat ~/{STORE}/service.env",
    ):
        result = run_hook(HOOK, tool("Bash", command=value))
        assert decision(result) == "deny", value


def test_front_end_cli_is_refused(run_hook):
    for command in (
        't3 thread start . "do X"',
        "t3 --version",
        "~/.local/bin/t3 thread send T hi",
        "git status && t3 thread list",
        "npx t3@latest thread list",
        "bunx t3 thread list",
        "pnpm dlx t3 thread list",
        "yarn dlx t3@0.1.13 thread list",
        "npm exec t3 -- thread list",
        "env FOO=1 t3 thread list",
        "timeout 10 t3 thread list",
        "FOO=1 t3 thread list",
        "echo $(t3 thread list)",
        "bash -c 't3 thread list'",
    ):
        result = run_hook(HOOK, tool("Bash", command=command))
        assert decision(result) == "deny", command
        assert "owner login" in reason(result), command


def test_front_end_cli_refused_for_the_orchestrator_too(run_hook, instance_dir):
    result = run_hook(
        HOOK, tool("Bash", command="t3 thread list"), project_dir=str(instance_dir)
    )
    assert decision(result) == "deny"


def test_words_that_only_mention_t3_are_allowed(run_hook):
    for command in (
        "git commit -m 'gate: fence t3'",
        "grep -rn t3 docs",
        "ls t3code",
        "python3 t3.py",
    ):
        assert decision(run_hook(HOOK, tool("Bash", command=command))) == "allow", (
            command
        )


def test_backticks_in_literal_text_are_not_commands(run_hook):
    tick = "`"
    for command in (
        f"git commit -m 'refuse {tick}t3 --version{tick}'",
        f"python3 - <<'EOF'\nprint('{tick}t3 x{tick}')\nEOF",
        f'cat <<"EOF" > notes.md\nrun {tick}t3 thread list{tick}\nEOF',
    ):
        assert decision(run_hook(HOOK, tool("Bash", command=command))) == "allow", (
            command
        )


def test_substitution_in_double_quotes_still_refused(run_hook):
    tick = "`"
    for command in (
        f'echo "{tick}t3 thread list{tick}"',
        'echo "$(t3 thread list)"',
        "cat <<EOF\n$(t3 thread list)\nEOF",
    ):
        assert decision(run_hook(HOOK, tool("Bash", command=command))) == "deny", (
            command
        )
