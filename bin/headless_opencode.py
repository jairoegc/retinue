# ----------------------------------------------------------------------------
#  FILE     headless_opencode.py
#  PURPOSE  Build the opencode run argv and parse its JSON event stream.
#  PART OF  retinue
#  CREATED  2026-11-10
# ----------------------------------------------------------------------------
#  READ     Event shapes are literal `opencode run --format json` output.
#           The answer is the LAST text part, never a join of all of them.
# ----------------------------------------------------------------------------
"""OpenCode headless backend: argv, parsing, account layout and the run."""

import json
import logging
import os
import re
import signal
import subprocess
import time
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import replace
from pathlib import Path

import agents_md
import oc_permissions
import product
import run_env
import sandbox
from headless import RunResult, RunSpec
from opencode_gate import gate_live, plugin_list

logger = logging.getLogger(__name__)

NO_JSON = "no-json"
NO_TEXT = "no-text"
SUBTYPE_ERROR = "error"
SUBTYPE_GATE_NOT_LIVE = "gate-not-live"
SUBTYPE_TIMEOUT = "timeout"
SUBTYPE_NOT_STARTED = "not-started"
SUBTYPE_MAX_TURNS = "max-turns"
SUBTYPE_SANDBOX_UNAVAILABLE = sandbox.SUBTYPE_SANDBOX_UNAVAILABLE
STDERR_TAIL_CHARS = 500
ERROR_DETAIL_CHARS = 500
# The OpenCode agent every headless run uses. It exists only in the run's own
# config file, which carries its rules and step limit.
RUN_AGENT = product.unit("run")
RUNS_DIR = "runs"
PROJECT_CONFIG_NAMES = ("opencode.json", "opencode.jsonc")
DEFAULT_ACCOUNTS_ROOT = product.data_dir() / "opencode"
# OpenCode launches this instead of `claude`, so the cwd picks the org login.
CLAUDE_LOGIN_WRAPPER = run_env.CLAUDE_LOGIN_WRAPPER
CLAUDE_AGENT_PROVIDER = "claude-agent"

# --[ 1. command ]------------------------------------------------------------


def opencode_command(
    binary: str,
    model: str,
    prompt: str,
    agent: str | None = None,
    session: str | None = None,
) -> list[str]:
    """Build the opencode argv for one standalone JSON run.

    Args:
        binary: opencode executable, as found on PATH or an absolute path.
        model: provider/model id passed to `-m`.
        prompt: the request text, passed as one argument.
        agent: OpenCode agent whose rules and step limit the run takes.
        session: session id to continue.

    Returns:
        The full argv, binary first.
    """
    argv = [binary, "run", "--standalone", "-m", model]
    if agent:
        argv += ["--agent", agent]
    if session:
        argv += ["--session", session]
    return argv + [prompt, "--format", "json"]


# A resume must still find a session the account has had for a while: the
# list is newest-first and 100 by default.
SESSION_LIST_LIMIT = 1000


def session_list_command(binary: str) -> list[str]:
    """The argv that lists an account's sessions as JSON."""
    return [
        binary, "session", "list", "--standalone", "--format", "json",
        "--max-count", str(SESSION_LIST_LIMIT),
    ]  # fmt: skip


# --[ 2. event parsing ]------------------------------------------------------
#
# Pure: lines in, RunResult out. Never raises. A line that is not a JSON
# object is skipped, so stray log text between events does no harm.


def _as_event(line: str) -> dict | None:
    try:
        event = json.loads(line)
    except (ValueError, TypeError):
        return None
    return event if isinstance(event, dict) else None


def _numeric_cost(part: dict) -> float | None:
    cost = part.get("cost")
    if isinstance(cost, bool) or not isinstance(cost, (int, float)):
        return None
    return float(cost)


def _session_id(event: dict) -> str | None:
    part = event.get("part")
    for source in (event, part if isinstance(part, dict) else {}):
        session_id = source.get("sessionID")
        if session_id:
            return session_id
    return None


def _error_detail(event: dict) -> str:
    """One line from an error event: name, message, status and body."""
    error = event.get("error")
    if not isinstance(error, dict):
        return str(error or event.get("message") or "error")[:ERROR_DETAIL_CHARS]
    data = error.get("data") if isinstance(error.get("data"), dict) else {}
    parts = [str(error.get("name") or "")]
    for value in (data.get("message"), error.get("message")):
        if isinstance(value, str) and value:
            parts.append(value)
    status = data.get("statusCode")
    if isinstance(status, int) and not isinstance(status, bool):
        parts.append(f"status {status}")
    body = data.get("responseBody")
    if isinstance(body, str) and body:
        parts.append(body)
    return ": ".join(p for p in parts if p)[:ERROR_DETAIL_CHARS]


def _subtype(
    ok: bool, saw_error: bool, saw_json: bool, turns: int, step_limit: int | None
) -> str:
    if ok:
        return "success"
    if saw_error:
        return SUBTYPE_ERROR
    if not saw_json:
        return NO_JSON
    if step_limit is not None and turns >= step_limit:
        return SUBTYPE_MAX_TURNS
    return NO_TEXT


def parse_events(
    lines: Iterable[str], exit_code: int = 0, step_limit: int | None = None
) -> RunResult:
    """Reduce one OpenCode event stream to a RunResult.

    Args:
        lines: One JSON event per item, as `opencode run --format json` prints.
            Non-JSON and non-object items are skipped.
        exit_code: the process return code, passed through unchanged.
        step_limit: the run agent's step limit, if any.

    Returns:
        A RunResult. ok is True only when a text event was seen and no error
        event was. A run with events but no text that used every step is
        max-turns, not no-text: the limit ended it, so a retry on another
        provider would end the same way. cost_usd sums numeric step_finish
        costs (bools and strings ignored), or is None when none was numeric.
        stderr_tail is empty; the caller fills it. error_detail joins what
        every error event said, apart from the text.
    """
    saw_json = False
    saw_text = False
    saw_error = False
    text = ""
    session_id = None
    turns = 0
    cost_total: float | None = None
    errors: list[str] = []

    for line in lines:
        event = _as_event(line)
        if event is None:
            continue
        saw_json = True
        if session_id is None:
            session_id = _session_id(event)
        kind = event.get("type")
        part = event.get("part") if isinstance(event.get("part"), dict) else {}
        if kind == "text" and isinstance(part.get("text"), str):
            saw_text = True
            text = part["text"]
        elif kind == "step_finish":
            turns += 1
            cost = _numeric_cost(part)
            if cost is not None:
                cost_total = (cost_total or 0.0) + cost
        elif kind == "error":
            saw_error = True
            errors.append(_error_detail(event))

    ok = saw_text and not saw_error
    return RunResult(
        ok=ok,
        text=text,
        session_id=session_id,
        subtype=_subtype(ok, saw_error, saw_json, turns, step_limit),
        turns=turns or None,
        cost_usd=cost_total,
        exit_code=exit_code,
        stderr_tail="",
        error_detail="; ".join(errors)[:ERROR_DETAIL_CHARS],
    )


# --[ 3. account layout ]------------------------------------------------------
#
# One directory per provider+org holds the XDG config, data, state and cache
# of that account alone, so two accounts never share a login or a session
# store. HOME stays the caller's real home (see opencode_env). This section
# writes config only; credentials are the operator's step.


def _check_part(label: str, value: str) -> None:
    unsafe = (
        not value or "/" in value or ".." in value or any(ch.isspace() for ch in value)
    )
    if unsafe:
        raise ValueError(f"unsafe account {label}: {value!r}")


def account_dir(provider: str, org: str, root: Path = DEFAULT_ACCOUNTS_ROOT) -> Path:
    """Return the directory of one provider+org account.

    Args:
        provider: provider name, one path-safe word.
        org: organization name, one path-safe word.
        root: parent of all account directories.

    Returns:
        `<root>/<provider>-<org>`.

    Raises:
        ValueError: a part is empty or holds `/`, `..` or whitespace, or the
            provider holds `-`.
    """
    _check_part("provider", provider)
    _check_part("org", org)
    # The directory is "<provider>-<org>": a dash in the provider would let
    # two different pairs land in the same account.
    if "-" in provider:
        raise ValueError(f"unsafe account provider: {provider!r}")
    return root / f"{provider}-{org}"


def link_shared_config(account: Path, names: Iterable[str], home: Path) -> list[str]:
    """Link each named ~/.config folder into the account's XDG config.

    Idempotent. A real folder already in the account (a tool run there before
    the link existed, with no login) is moved aside to `<name>.moved-<time>`,
    never deleted. A missing source is skipped, so a tool the operator never
    logged into stays absent rather than empty.

    Returns:
        The names that are linked after the call.
    """
    linked = []
    for name in names:
        source = home / ".config" / name
        target = account / "config" / name
        if not source.exists():
            continue
        if target.is_symlink():
            if target.resolve() == source.resolve():
                linked.append(name)
                continue
            target.unlink()
        elif target.exists():
            aside = target.with_name(f"{name}.moved-{int(time.time())}")
            target.rename(aside)
            logger.warning(
                "moved %s aside to %s to link %s", target, aside.name, source
            )
        target.symlink_to(source)
        linked.append(name)
    return linked


def prepare_account(
    account: Path,
    instance_root: Path,
    plugin_dir: Path | None,
    provider_block: dict,
    shared_config: Iterable[str] = (),
    websearch: str | None = None,
) -> Path:
    """Create the account's XDG dirs and opencode config.

    Idempotent. Never writes auth or keys.

    Args:
        account: the account directory.
        instance_root: accepted and ignored; no instance pointer is written
            any more. Kept so bin/delegate.py's call stays unchanged.
        plugin_dir: gate plugin to list in the config; None omits it.
        provider_block: the config's `provider` mapping.
        shared_config: ~/.config folders to link in (see link_shared_config).
        websearch: the web search provider to write into the config; None
            writes none (a headless run then gets it turned off, see
            write_run_config).

    Returns:
        Path of the written `opencode.json`.
    """
    for name in ("config", "data", "state", "cache"):
        (account / name).mkdir(parents=True, exist_ok=True)
    link_shared_config(account, shared_config, Path.home())

    config: dict = {
        "$schema": "https://opencode.ai/config.json",
        "provider": provider_block,
        # OpenCode 2.4 automations run shell on a timer after one approval,
        # outside the tool hooks the gate judges. Scheduling is bin/schedule.py.
        "automations": False,
    }
    if plugin_dir is not None:
        config["plugins"] = plugin_list(plugin_dir)
    if websearch:
        # Only an opt-in lives in the account: the server's own sessions can
        # answer OpenCode's provider form, headless runs cannot (see
        # write_run_config, which turns it off for them).
        config["websearch"] = {"provider": websearch}
    config_file = account / "config" / "opencode.json"
    config_file.write_text(json.dumps(config, indent=2))
    return config_file


def default_provider_block(opencode_provider: str) -> dict:
    """Return the provider config OpenCode needs when the roster gives none.

    Args:
        opencode_provider: the OpenCode provider id.

    Returns:
        The claude-agent model list for `claude-agent`, else an empty dict.
    """
    if opencode_provider != CLAUDE_AGENT_PROVIDER:
        return {}
    return {CLAUDE_AGENT_PROVIDER: {"models": {"haiku": {}, "sonnet": {}, "opus": {}}}}


def _strip_jsonc(text: str) -> str:
    # Comments and trailing commas out, string contents untouched.
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            out.append(text[i : j + 1])
            i = j + 1
        elif text.startswith("//", i):
            i = text.find("\n", i) if "\n" in text[i:] else n
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end < 0 else end + 2
        else:
            out.append(ch)
            i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def _read_config(path: Path) -> dict:
    try:
        data = json.loads(_strip_jsonc(path.read_text()))
    except (OSError, ValueError):
        logger.warning("could not read opencode config %s", path)
        return {}
    return data if isinstance(data, dict) else {}


def _servers_of(config: Mapping) -> dict:
    # V2 keeps servers under `mcp.servers`; V1 put them directly under `mcp`.
    block = config.get("mcp")
    if not isinstance(block, Mapping):
        return {}
    servers = block.get("servers")
    if isinstance(servers, Mapping):
        return {k: v for k, v in servers.items() if isinstance(v, Mapping)}
    return {
        k: v
        for k, v in block.items()
        if isinstance(v, Mapping) and ("type" in v or "url" in v or "command" in v)
    }


def project_mcp_servers(folder: Path) -> dict:
    """The MCP servers the project configs above a folder declare.

    Reads `opencode.json(c)` and `.opencode/opencode.json(c)` in the folder
    and each parent up to `/`, farthest first, so the closest file wins a
    name. A file that does not parse is skipped with a warning.

    Returns:
        Server name to server config, in V2 shape.
    """
    chain = [folder.resolve(), *folder.resolve().parents]
    servers: dict = {}
    for directory in reversed(chain):
        for base in (directory, directory / ".opencode"):
            for name in PROJECT_CONFIG_NAMES:
                path = base / name
                if path.is_file():
                    servers.update(_servers_of(_read_config(path)))
    return servers


def folder_mcp_server_names(agent: Mapping) -> list[str]:
    """The MCP servers an OpenCode run in this agent's own folder can reach.

    The agent's `home` is where its runs start, so that is the folder whose
    configs (and those above it) declare the servers.
    """
    home = agent.get("home")
    if not isinstance(home, str) or not home:
        return []
    return oc_permissions.server_names(project_mcp_servers(Path(home).expanduser()))


def skill_folders(folder: Path) -> tuple[list[Path], list[Path]]:
    """The run folder's skills: (skill roots, resolved link targets).

    A skill linked into `.claude/skills` from elsewhere resolves outside the
    run's folder; the run must be allowed to read it there.
    """
    root = folder / ".claude" / "skills"
    if not root.is_dir():
        return [], []
    targets: list[Path] = []
    for entry in sorted(root.iterdir()):
        if entry.is_symlink():
            target = entry.resolve()
            if target.is_dir() and target not in targets:
                targets.append(target)
    return [root], targets


def write_run_config(
    account: Path,
    base_config: Path,
    rules: list[dict],
    servers: Mapping,
    skills: Iterable[Path] = (),
    step_limit: int | None = None,
    folder_rules: str | None = None,
) -> Path:
    """Write one run's own config file and return its path.

    The file is the account config plus the run agent, the folder's MCP
    servers and its skills. Its name is unique, so parallel runs on one
    account never share or overwrite it; the caller removes it, and the
    rules file beside it (see rules_file_of).

    Args:
        account: the account directory.
        base_config: the account's opencode.json.
        rules: the run agent's permission rules (see oc_permissions).
        servers: MCP servers to declare, V2 shape.
        skills: absolute skill folders.
        step_limit: the run agent's step limit; None sets none.
        folder_rules: the folder's compiled CLAUDE.md, written beside the
            config and listed under `instructions`; None lists none.
    """
    config = _read_config(base_config)
    # OpenCode's own web search needs a provider; with none chosen it raises a
    # "Choose a web search provider" form, which a headless run cancels and
    # ends on. Off unless the account config names a provider: the queries
    # would otherwise reach a third-party search service unasked.
    config.setdefault("websearch", False)
    agent: dict = {"mode": "primary", "permissions": rules}
    if step_limit is not None:
        agent["steps"] = step_limit
    config["agents"] = {**config.get("agents", {}), RUN_AGENT: agent}
    if servers:
        config["mcp"] = {"servers": dict(servers)}
    listed = [str(path) for path in skills]
    if listed:
        config["skills"] = listed
    runs = account / "config" / RUNS_DIR
    runs.mkdir(parents=True, exist_ok=True)
    path = runs / f"run-{uuid.uuid4().hex}.json"
    if folder_rules is not None:
        rules_file = rules_file_of(path)
        rules_file.write_text(folder_rules)
        config["instructions"] = [*config.get("instructions", []), str(rules_file)]
    path.write_text(json.dumps(config, indent=2))
    return path


def rules_file_of(run_config: Path) -> Path:
    """The folder-rules file a run config may list, beside it."""
    return run_config.with_suffix(".rules.md")


def folder_rules(folder: Path) -> str | None:
    """The folder's CLAUDE.md, compiled, when OpenCode would not read it.

    Runs keep the Claude compatibility path off, so OpenCode reads a
    folder's AGENTS.md but never its CLAUDE.md. A company repo keeps only
    CLAUDE.md (with `@` imports), and nothing is written into it: the run
    gets the compiled text through its own config instead.
    """
    claude_md = folder / "CLAUDE.md"
    if not claude_md.is_file() or (folder / "AGENTS.md").exists():
        return None
    try:
        return agents_md.compile_instructions(claude_md)
    except agents_md.InstructionsError as exc:
        logger.warning("%s not compiled for the run: %s", claude_md, exc)
        return None


def opencode_env(
    account: Path,
    config_file: Path,
    base: Mapping[str, str],
    delegated_env: str | None = None,
    extra: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Build the child environment: nine names (ten when delegated), plus
    the caller's `extra`, no more.

    Args:
        account: the account directory.
        config_file: file for OPENCODE_CONFIG.
        base: environment to take HOME and PATH from; nothing else is copied.
        delegated_env: the gate's delegation marker, set to "1" when named.
        extra: names the caller sets (the run's agent and run id); the
            fixed names above win over them.

    Returns:
        The complete environment for the opencode process.

    Raises:
        ValueError: base has no HOME, or an empty one.
    """
    return run_env.opencode_env(account, config_file, base, delegated_env, extra)


# --[ 4. run ]-----------------------------------------------------------------
#
# Owns the model process and its lifetime. The gate canary runs first: a
# gate that is not provably live means the model is never started. A timeout
# kills the whole process group, since opencode spawns children.


def _failure(subtype: str, text: str) -> RunResult:
    return RunResult(
        ok=False,
        text=text,
        session_id=None,
        subtype=subtype,
        turns=None,
        cost_usd=None,
        exit_code=-1,
        stderr_tail="",
    )


def run_opencode(
    spec: RunSpec,
    model: str,
    account: Path,
    config_file: Path,
    opencode_bin: str,
    plugin_dir: Path | None,
    timeout_seconds: float = 600,
    gate_check=gate_live,
    delegated_env: str | None = None,
    mounts: "sandbox.Mounts | None" = None,
    sandbox_check=sandbox.available,
) -> RunResult:
    """Run one opencode request behind a live-gate check.

    The run gets its own config file (see write_run_config): the roster's
    tools as the run agent's rules, the granted folders, the folder's MCP
    servers and skills, and max_turns as the step limit. It is removed when
    the run ends, however it ends.

    Args:
        spec: the run description.
        model: provider/model id.
        account: the account directory.
        config_file: the account's opencode.json.
        opencode_bin: opencode executable.
        plugin_dir: gate plugin directory the canary must prove live.
        timeout_seconds: hard limit for the model run.
        gate_check: canary function; injectable for tests.
        delegated_env: the gate's delegation marker, passed to the run.
        mounts: when set, the run and its gate canary start inside a
            bubblewrap sandbox with these mounts (headless-run-sandbox).
        sandbox_check: says why bwrap cannot run here, or None; injectable.

    Returns:
        The parsed RunResult, or a failure with subtype sandbox-unavailable,
        gate-not-live, timeout or not-started. stderr_tail is set only when the parsed
        subtype is no-json, no-text or error.
    """
    prefix: list[str] = []
    if mounts is not None:
        reason = sandbox_check()
        if reason is None:
            try:
                prefix = sandbox.sandbox_argv(mounts)
            except ValueError as exc:
                reason = str(exc)
        if reason is not None:
            logger.warning("sandbox unavailable: %s", reason)
            return _failure(SUBTYPE_SANDBOX_UNAVAILABLE, reason)
        # The canary must prove the gate live for the process that runs:
        # same mounts, plus its own throwaway world.
        verdict = gate_check(opencode_bin, plugin_dir, wrap=_canary_wrap(mounts))
    else:
        verdict = gate_check(opencode_bin, plugin_dir)
    if not verdict.live:
        logger.warning("opencode gate not live: %s", verdict.reason)
        return _failure(SUBTYPE_GATE_NOT_LIVE, verdict.reason)

    try:
        run_config = _run_config(spec, account, config_file)
    except OSError as exc:
        logger.warning("could not write the run config: %s", exc)
        return _failure(SUBTYPE_NOT_STARTED, str(exc))
    try:
        return _run(
            spec,
            model,
            account,
            run_config,
            opencode_bin,
            timeout_seconds,
            delegated_env,
            prefix,
        )
    finally:
        run_config.unlink(missing_ok=True)
        rules_file_of(run_config).unlink(missing_ok=True)


def _canary_wrap(mounts: "sandbox.Mounts"):
    def wrap(world: Path) -> list[str]:
        return sandbox.sandbox_argv(replace(mounts, writable=(*mounts.writable, world)))

    return wrap


def _run_config(spec: RunSpec, account: Path, config_file: Path) -> Path:
    cwd = Path(spec.cwd)
    servers = project_mcp_servers(cwd)
    skills, skill_targets = skill_folders(cwd)
    rules = oc_permissions.permission_rules(
        spec.tools,
        oc_permissions.server_names(servers),
        granted=[Path(d) for d in spec.add_dirs],
        read_only=[*skill_targets, *(Path(d) for d in spec.read_dirs)],
    )
    return write_run_config(
        account,
        config_file,
        rules,
        servers,
        skills,
        spec.max_turns or None,
        folder_rules(cwd),
    )


def _run(
    spec: RunSpec,
    model: str,
    account: Path,
    run_config: Path,
    opencode_bin: str,
    timeout_seconds: float,
    delegated_env: str | None,
    prefix: list[str] | None = None,
) -> RunResult:
    try:
        env = opencode_env(account, run_config, os.environ, delegated_env, spec.env_set)
    except ValueError as exc:
        logger.warning("could not build opencode env: %s", exc)
        return _failure(SUBTYPE_NOT_STARTED, str(exc))
    argv = opencode_command(
        opencode_bin, model, spec.prompt, agent=RUN_AGENT, session=spec.resume
    )
    if prefix:
        argv = [*prefix, *argv]
        env = {**env, **sandbox.GIT_NO_PROMPT}
    try:
        proc = subprocess.Popen(
            argv,
            cwd=spec.cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
    except OSError as exc:
        logger.warning("could not start opencode: %s", exc)
        return _failure(SUBTYPE_NOT_STARTED, str(exc))
    try:
        stdout, stderr = proc.communicate(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        logger.warning("opencode timed out after %ss", timeout_seconds)
        return _failure(SUBTYPE_TIMEOUT, f"timed out after {timeout_seconds}s")

    result = parse_events(stdout.splitlines(), proc.returncode, spec.max_turns or None)
    if result.subtype in (NO_JSON, NO_TEXT, SUBTYPE_ERROR):
        result = replace(result, stderr_tail=stderr[-STDERR_TAIL_CHARS:])
    return result


# --[ 5. sessions ]------------------------------------------------------------
#
# `--session` with an id the account does not hold starts a new session under
# that id, silently. A resume asks the account first.


def session_exists(
    session_id: str,
    account: Path,
    config_file: Path,
    opencode_bin: str,
    cwd: Path,
    timeout_seconds: float = 60,
) -> bool | None:
    """Whether the account still holds a session.

    Returns:
        True or False from the account's session list; None when the list
        could not be read (not started, timed out, or not the JSON shape
        expected: a list of objects with an `id`).
    """
    try:
        env = opencode_env(account, config_file, os.environ)
        proc = subprocess.run(
            session_list_command(opencode_bin),
            check=False,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("could not list opencode sessions: %s", exc)
        return None
    try:
        listed = json.loads(proc.stdout)
    except ValueError:
        return None
    if not isinstance(listed, list) or not all(isinstance(s, dict) for s in listed):
        return None
    return any(s.get("id") == session_id for s in listed)
