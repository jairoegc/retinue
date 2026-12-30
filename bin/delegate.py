# ----------------------------------------------------------------------------
#  FILE     delegate.py
#  PURPOSE  Run one roster agent as `opencode run` inside its own repo.
#  PART OF  retinue
#  CREATED  2026-10-16
# ----------------------------------------------------------------------------
#  WHY      A subagent would load the orchestrator's CLAUDE.md chain; a
#           separate process in the agent's repo loads its own rules, hooks
#           and skills, including a company repo's own.
#  READ     Roster, delegation note and the gate's names come from the
#           operator's instance (bin/instance.py), never from this file.
#  GOTCHA   The gate's delegated env var is what stops the child from
#           recording or using approvals: the orchestrator writes its
#           prompt, not the operator.
# ----------------------------------------------------------------------------
"""Delegate a prompt to a roster agent.

Usage:
    python3 bin/delegate.py <agent> "<prompt>" [--resume] [--model <alias>]

Runs fresh by default. `--resume` continues the agent's last stored session.
`--model` overrides the agent's own model for this run only.
"""

import json
import logging
import os
import re
import subprocess  # noqa: F401  (tests patch delegate.subprocess.run)
import sys
import threading
import time
import uuid
from collections.abc import Collection, Mapping
from datetime import datetime
from mailbox import AGENT_ENV, RUN_ENV, TASK_ENV
from pathlib import Path

import ledger
import memory_save
import run_env
import runtime
import sandbox
import state_paths
from addressing import AddressError, Directory
from grants import ROUTINE_ENV, agent_for_dir, load_grants
from headless import RunSpec
from headless_opencode import (
    DEFAULT_ACCOUNTS_ROOT as ACCOUNTS_ROOT,
)
from headless_opencode import (
    NO_JSON as OC_NO_JSON,
)
from headless_opencode import (
    NO_TEXT as OC_NO_TEXT,
)
from headless_opencode import (
    SUBTYPE_ERROR as OC_ERROR,
)
from headless_opencode import (
    SUBTYPE_GATE_NOT_LIVE,
    SUBTYPE_NOT_STARTED,
    SUBTYPE_SANDBOX_UNAVAILABLE,
    account_dir,
    folder_mcp_server_names,
    prepare_account,
    run_opencode,
    session_exists,
)
from instance import (
    InstanceError,
    read_roster,
    require_opencode_bin,
)
from model_tiers import (
    Resolution,
    budget_passes,
    candidates,
    has_tiers,
    resolve_model,
    tier_of,
)
from opencode_providers import price_of, provider_blocks
from provider_health import with_health
from provider_policy import (
    ProviderPolicyError,
    crossing_refusal,
    opencode_provider_of,
    org_providers,
    refuse_if_violating,
)
from runtime import (
    DELEGATED_ENV,
    DELEGATIONS_DIR,
    INSTANCE,
    INSTANCE_HOME,
    LEDGER_PATH,
    OPENCODE_PLUGIN_DIR,
    ROSTER_PATH,
    SESSIONS_PATH,
    SUMMONER_ENV,
    DelegationError,
    check_harness,
    check_provider_env,
)

logger = logging.getLogger("delegate")

# A run that never reached the model spent nothing: not ledgered.
NOT_REACHED_MODEL = (
    SUBTYPE_GATE_NOT_LIVE,
    SUBTYPE_NOT_STARTED,
    SUBTYPE_SANDBOX_UNAVAILABLE,
)
# An OpenCode run fails over to the next provider only when the model call
# itself failed. The gate is the same on every provider, the environment is
# ours, and a timeout would spend another ten minutes on no evidence.
RETRYABLE_PROVIDER_FAILURES = (OC_ERROR, OC_NO_JSON, OC_NO_TEXT)
# One attempt per provider: a spent limit or a dead balance fails every model
# of that provider the same way, and the operator's day is not endless.
MAX_PROVIDER_ATTEMPTS = 3
# Design D8: fail over only when another provider can help. A prompt too long,
# a malformed request or a content refusal fails the same way everywhere, so
# it stops. Read in order: the specific stops first (a context error may come
# as a 400 or a 500), then what another provider may not share (a billing
# error may come as a 400), then a bare bad request. Anything else is
# unknown and fails over, as before.
FAILOVER, STOP, UNKNOWN = "failover", "stop", "unknown"
_STOP_SPECIFIC = re.compile(
    r"context[ _-]?(length|window)|maximum context|too many tokens"
    r"|prompt is too long|content[ _-]?(policy|filter|management)"
    r"|safety (system|filter|policy)|blocked for safety|\brefusal\b",
    re.IGNORECASE,
)
_FAILOVER_TEXT = re.compile(
    r"quota|insufficient[ _-]?(balance|funds|credit)|billing|credit balance"
    r"|payment required|unauthori[sz]ed|forbidden|authentication"
    r"|invalid[ _-]?(x-)?api[ _-]?key|permission denied|rate[ _-]?limit"
    r"|too many requests|overloaded|unavailable|bad gateway|gateway timeout"
    r"|internal server error",
    re.IGNORECASE,
)
_STOP_REQUEST = re.compile(r"invalid[ _-]?request|bad request", re.IGNORECASE)
_RATE_LIMIT = re.compile(
    r"\b429\b|rate[ _-]?limit|too many requests|per min(ute)?\b|\b[TR]PM\b",
    re.IGNORECASE,
)
# A number counts as an HTTP status only next to a word that says so.
_STATUS = re.compile(
    r"\b(?:status(?:[ _]?code)?|http|code)\W{0,3}(\d{3})\b", re.IGNORECASE
)
# Claude Code's own aliases; on OpenCode they mean `claude-agent/<alias>`.
CLAUDE_MODEL_ALIASES = ("opus", "sonnet", "haiku")
CLAUDE_AGENT_PROVIDER = "claude-agent"
# Absolute: systemd timers run without ~/.local/bin on PATH.
# The engine's own line, after the instance's note: how a headless run
# reaches the mailbox. One plain call of the absolute script path, which
# is the only shape the gate lets through (guard_secrets, section 3).
MAILBOX_SCRIPT = Path(__file__).resolve().parent / "mailbox.py"
MAILBOX_NOTE = (
    "If you are blocked, or must escalate to the orchestrator, post to the "
    "agent mailbox: run `python3 {script} post {orchestrator} blocker "
    '"<what you need>"` (or `escalation`) alone, as one plain command with '
    "no pipes, redirects, `$` or other commands; at most 4,000 characters. "
    "To answer a mailbox question, use `answer` with `--answers <N>` for "
    "m-N, addressed to whoever asked. You can only post, never read or wait."
).format(script=MAILBOX_SCRIPT, orchestrator=INSTANCE.orchestrator["id"])
# The org's approved Markdown, and drafts that never edit it. Same shape as
# the mailbox line: one plain call, one subcommand.
KNOWLEDGE_SCRIPT = Path(__file__).resolve().parent / "knowledge.py"
KNOWLEDGE_NOTE = (
    "Before answering from memory about an org's standards, decisions or "
    "procedures, read its approved Markdown: run "
    f'`python3 {KNOWLEDGE_SCRIPT} search <org> "<terms>"` and '
    f"`python3 {KNOWLEDGE_SCRIPT} read <org> <document> [--heading "
    "<heading>]` alone, as one plain command; a read returns the revision. "
    "To change a document, write the new text to a file and run "
    f"`python3 {KNOWLEDGE_SCRIPT} propose <org> <document> --revision "
    "<revision> --change <file>`: it writes a draft for the operator and "
    "never edits the document."
)
# OpenCode checks every part of a shell line against the run's allow-list,
# so one disallowed word (`cd`, `cat`, a variable) refuses the whole call.
SHELL_NOTE = (
    "Shell: each call is one plain command that starts with a program your "
    "tools allow (for example `python3 <script> <args>`), run from your "
    "repo, which is already the working directory. No `cd`, variables, "
    "`;`, `&&`, pipes or redirects: any of them refuses the whole call. "
    "Read files with the Read, Grep and Glob tools, not `cat` or `ls`."
)

DELEGATION_NOTE = (
    INSTANCE.prompt("delegation-note")
    + "\n\n"
    + SHELL_NOTE
    + "\n\n"
    + MAILBOX_NOTE
    + "\n\n"
    + KNOWLEDGE_NOTE
)
# The run's allow-list must name the post, or the run denies it before any
# hook (found live 2026-11-16). Only `post`, only this script; the gate still
# checks the line's shape and the delegated marker.
MAILBOX_TOOL = f"Bash(python3 {MAILBOX_SCRIPT} post:*)"
# The knowledge contract, one subcommand per entry: reading the org's
# approved Markdown, and drafting an update that never edits it.
KNOWLEDGE_TOOLS = tuple(
    f"Bash(python3 {KNOWLEDGE_SCRIPT} {sub}:*)" for sub in ("search", "read", "propose")
)


def run_tools(agent: dict) -> tuple:
    """The agent's own allow-list plus the mailbox post and the knowledge CLI."""
    return (*agent["allowed_tools"], MAILBOX_TOOL, *KNOWLEDGE_TOOLS)


# --[ 1. preconditions ]------------------------------------------------------
#
# Everything that makes a run refuse to start. Each check names the fix.


def agent_id(name: str, roster: dict) -> str:
    """The roster id a delegation names, in any addressing.py form.

    Raises:
        DelegationError: no agent or more than one, or an implicit agent
            (a repo that is not on the roster: it has no tools or grants
            to delegate with until it is recruited).
    """
    if name in roster["agents"]:
        return name
    try:
        found = Directory(
            roster, INSTANCE.repo_root(), INSTANCE.data.get("orgs", {})
        ).resolve(name)
    except AddressError as exc:
        valid = sorted(n for n, a in roster["agents"].items() if a.get("delegable"))
        raise DelegationError(f"{exc} Valid: {', '.join(valid)}") from exc
    if found.implicit:
        raise DelegationError(
            f"{found.id} is not on the roster, so it cannot be delegated to. "
            f"Recruit it first: python3 bin/recruit.py {found.home}"
        )
    return found.id


def resolve_agent(name: str, roster: dict) -> dict:
    agent = roster["agents"].get(name)
    if agent is None or not agent.get("delegable"):
        valid = sorted(n for n, a in roster["agents"].items() if a.get("delegable"))
        raise DelegationError(f"Unknown agent {name!r}. Valid: {', '.join(valid)}")
    return agent


def check_provider_policy(roster: dict, agent_name: str) -> None:
    """Refuse an agent whose own roster record breaks the provider policy.

    Raises:
        DelegationError: the policy's message, for this one agent only.
    """
    try:
        refuse_if_violating(
            roster,
            agent_name,
            INSTANCE.data["orgs"],
            servers_of=folder_mcp_server_names,
        )
    except ProviderPolicyError as exc:
        raise DelegationError(str(exc)) from exc


def reachable_providers(agent: dict) -> tuple[str, ...] | None:
    """Return the providers this agent can run on.

    An agent that names an ordered `providers` list reaches exactly those;
    one without a list reaches every provider the org lists, so None leaves
    the org's order to decide.
    """
    listed = agent.get("providers")
    if isinstance(listed, list) and listed:
        return tuple(listed)
    return None


def resolve_tier(
    roster: dict,
    agent_name: str,
    agent: dict,
    tier: str | None,
    explicit: str | None = None,
    passes=None,
) -> Resolution | None:
    """Choose this run's model, or None when the roster names no tiers.

    A roster without tiers keeps the old behaviour: the agent's own provider
    and model, or the explicit one, untouched.

    Raises:
        DelegationError: nothing in the org's list serves the tier.
    """
    if not has_tiers(roster):
        return None
    chosen = resolve_model(
        roster,
        agent.get("org"),
        tier_of(agent, tier),
        explicit,
        providers=reachable_providers(agent),
        passes=passes,
    )
    if not chosen.ok:
        raise DelegationError(f"{agent_name}: {chosen.reason}")
    return chosen


def read_paths(agent: dict) -> tuple[str, ...]:
    """The roster `reads` entries that are paths on this machine.

    A run may read them but never edit them. Entries that name a source
    rather than a path (`Jira`, `Confluence`) and paths that do not exist
    are left out.
    """
    found: list[str] = []
    home = Path(agent["home"]).expanduser().resolve()
    for entry in agent.get("reads") or []:
        if not isinstance(entry, str) or not entry.startswith(("/", "~/")):
            continue
        path = Path(entry).expanduser().resolve()
        if path.exists() and path != home and str(path) not in found:
            found.append(str(path))
    return tuple(found)


def check_gate_installed(home: Path, agent: dict | None = None) -> None:
    """Refuse a run whose harness would not be gated.

    Thin wrapper: runtime owns the check, and this name stays so a patch of
    delegate.check_gate_installed still replaces what delegate() calls.
    """
    runtime.check_gate_installed(home, agent)


# --[ 2. sessions ]-----------------------------------------------------------
#
# The last session id per agent is always stored but only resumed on
# request: a resume replays the whole transcript, and with a cold prompt
# cache it costs more than a fresh run (design D3).


def load_sessions() -> dict:
    """Return this agent's stored session ids, or {} when none are stored."""
    return runtime.load_sessions(SESSIONS_PATH)


# brief.py delegates in parallel threads; without this, two read-modify-
# writes interleave and one agent's session id is lost.
_SESSIONS_LOCK = threading.Lock()


def save_session(agent_name: str, session_id: str, provider: str | None = None) -> None:
    """Store one agent's last session; OpenCode runs also store its account."""
    value = (
        session_id
        if provider is None
        else {"session": session_id, "provider": provider}
    )
    with _SESSIONS_LOCK:
        sessions = load_sessions()
        sessions[agent_name] = value
        SESSIONS_PATH.parent.mkdir(parents=True, exist_ok=True)
        SESSIONS_PATH.write_text(json.dumps(sessions, indent=2) + "\n")


def stored_session(agent_name: str) -> tuple[str, str | None] | None:
    """The stored session id and, for an OpenCode run, the provider it lives in.

    A bare id is a record from before the cutover to OpenCode: it names no
    provider.
    """
    value = load_sessions().get(agent_name)
    if isinstance(value, str):
        return value, None
    if isinstance(value, dict) and isinstance(value.get("session"), str):
        provider = value.get("provider")
        return value["session"], provider if isinstance(provider, str) else None
    return None


def opencode_model(explicit: str) -> str:
    """An explicit `--model` as OpenCode names it.

    The Claude aliases (`opus`, `sonnet`, `haiku`) mean the subscription, so
    they become `claude-agent/<alias>`; a full id is passed through.
    """
    if explicit in CLAUDE_MODEL_ALIASES:
        return f"{CLAUDE_AGENT_PROVIDER}/{explicit}"
    return explicit


def summoner_id(roster: dict, cwd: Path) -> str:
    """The agent that is delegating: the one whose home holds `cwd`.

    Falls back to the orchestrator, which delegates from outside any agent
    home (a terminal, a scheduled routine). The pulse reads this to seat the
    delegated pet beside its summoner.
    """
    return agent_for_dir(cwd, roster) or INSTANCE.orchestrator["id"]


def mailbox_env(agent_name: str, routine: str | None) -> dict:
    """Who a headless post comes from: the agent and this run.

    Set by the runner, never by the model; mailbox.py also checks the run is
    still in this agent's folder.
    """
    run = f"{routine or 'delegated'}-{uuid.uuid4().hex[:8]}"
    return run_env.mailbox_env(agent_name, run, AGENT_ENV, RUN_ENV)


def run_task(task: str | None, env: Mapping[str, str]) -> str | None:
    """The task this run serves, as `task-N`: the explicit one, else the one
    the starting session carries in TASK_ENV, else None (run-logs spec)."""
    return ledger.task_key(task) or ledger.task_key(env.get(TASK_ENV))


def log_delegation(
    agent_name: str,
    session_id: str | None,
    resumed: bool,
    error: str | None = None,
    routine: str | None = None,
    ran_on: str | None = None,
    known: Collection[str] | None = None,
) -> None:
    # `ran_on` is `provider/tier/model`, so a later report can say what each
    # tier cost and where it ran. `error` lets doctor.py spot an agent whose runs keep failing (a dead
    # connector looks exactly like that) without probing anything.
    # `known` is the roster's agent ids: a name outside them is logged unattributed.
    named, unattributed = ledger.attribute(agent_name, known)
    record = {
        "at": time.time(),
        "agent": named,
        "unattributed": unattributed,
        "session_id": session_id,
        "resumed": resumed,
        "error": error,
        "routine": routine,
        "ran_on": ran_on,
    }
    ledger.append(DELEGATIONS_DIR, record, INSTANCE.timezone())
    if error:
        import annotate

        annotate.refresh(INSTANCE)  # a provider limit shows on the pets at once


# --[ 3. run ]----------------------------------------------------------------


def granted_dirs(agent_name: str, routine: str | None) -> tuple:
    """The folders this run's grants cover, as the run's extra folders."""
    return tuple(
        record["path"]
        for record in load_grants(INSTANCE_HOME)
        if record["agent"] == agent_name and record.get("routine") in (None, routine)
    )


def result_header(agent_name: str, result, chosen: Resolution | None) -> str:
    """The line above an answer: session, cost and, when tiered, the choice."""
    cost = result.cost_usd
    cost_text = f"${cost:.4f} est." if isinstance(cost, (int, float)) else "n/a"
    choice = f" | model {chosen.label()}" if chosen is not None else ""
    return (
        f"[{agent_name}] session {result.session_id} | "
        f"turns {result.turns} | cost {cost_text}{choice}"
    )


def delegate(
    agent_name: str,
    prompt: str,
    resume: bool = False,
    routine: str | None = None,
    model: str | None = None,
    tier: str | None = None,
    task: str | None = None,
) -> str:
    """Run a prompt in a roster agent's repo and return its attributed answer.

    Args:
        agent_name: roster id, e.g. `planner@acme`.
        prompt: the request, written for that agent.
        resume: continue the agent's last stored session instead of a
            fresh one. Only for follow-ups needing unreported material.
        routine: the scheduled routine this run belongs to. Its grants
            scoped to that routine apply only when this is set.
        model: model alias for this run only, e.g. `opus`. None keeps the
            one the agent's own model.
        tier: `smart`, `standard` or `fast` for this run only. The agent's
            own tier is the default; on a roster with no tiers it is unused.
        task: the mailbox task (task-N; N and t-N also read) this activation
            serves, for cost attribution. None inherits the starting
            session's RETINUE_TASK; without one the run is not tied to a task.

    Raises:
        DelegationError: unknown agent, unsafe environment, missing hooks,
            no model serving the tier, or a failed run.
    """
    roster = read_roster(ROSTER_PATH)
    agent_name = agent_id(agent_name, roster)
    agent = resolve_agent(agent_name, roster)
    check_provider_policy(roster, agent_name)
    task = run_task(task, os.environ)
    home = Path(agent["home"]).expanduser()
    check_harness(agent)
    check_provider_env()
    check_gate_installed(home, agent)
    return _run_opencode_agent(
        agent_name,
        agent,
        roster,
        prompt,
        home,
        routine,
        tier,
        task=task,
        resume=resume,
        model=model,
    )


# --[ 4. opencode run ]-------------------------------------------------------
#
# Every delegation runs here. A session is stored with the provider whose account holds it, and a resume runs in that
# same account (design D6): another account cannot see its store.


def agent_provider_block(roster: dict, provider: str) -> dict:
    """Return the `provider` mapping for one agent's OpenCode account config.

    Only the agent's own provider goes in, keyed by its OpenCode id. A provider
    with no block (one OpenCode already knows) yields {}: an empty entry under
    its id would read as a half-defined custom provider.
    """
    opencode_provider = opencode_provider_of(provider)
    block = provider_blocks(roster).get(opencode_provider)
    return {opencode_provider: block} if block else {}


def run_mounts(
    provider: str, account: Path, spec: RunSpec, loaded=None, home: Path | None = None
) -> "sandbox.Mounts | None":
    """The sandbox of one headless run, or None while the instance's
    `services.gate.headless_sandbox` is not true (headless-run-sandbox).

    Writable: the run's folder, its granted folders that exist, its account,
    the engine state (gate drafts, mailbox) and, for claude-agent, the org's
    Claude login, which claude writes to.
    """
    loaded = loaded or INSTANCE
    if loaded.service("gate").get("headless_sandbox") is not True:
        return None
    home = home or Path.home()
    writable = [Path(spec.cwd), account, state_paths.state_root(INSTANCE_HOME)]
    writable += [Path(d) for d in spec.add_dirs if Path(d).exists()]
    if provider == CLAUDE_AGENT_PROVIDER:
        import claude_login

        writable.append(claude_login.login_dir_for(loaded, Path(spec.cwd).resolve()))
    dirs, files = sandbox.hidden_paths(home, ACCOUNTS_ROOT)
    return sandbox.Mounts(
        writable=tuple(writable),
        hidden_dirs=dirs,
        hidden_files=files,
        reopen=(ACCOUNTS_ROOT,),
    )


def _run_opencode_agent(
    agent_name: str,
    agent: dict,
    roster: dict,
    prompt: str,
    home: Path,
    routine: str | None,
    tier: str | None = None,
    task: str | None = None,
    resume: bool = False,
    model: str | None = None,
) -> str:
    try:
        binary = str(require_opencode_bin(INSTANCE))
    except InstanceError as exc:
        raise DelegationError(f"{agent_name} runs on opencode, but {exc}") from exc
    tz = INSTANCE.timezone()
    now = datetime.now(tz)
    entries = ledger.read_months(LEDGER_PATH, now, now, tz)

    def check(provider: str, model: str) -> str | None:
        return crossing_refusal(
            INSTANCE, roster, agent.get("org"), provider, Path.cwd()
        ) or ledger.check_budget(roster, entries, provider, model, now, tz)

    check = with_health(roster, check)

    stored = stored_session(agent_name) if resume else None
    if resume and stored is None:
        raise DelegationError(f"No stored session for {agent_name}; run fresh.")
    session_id, session_provider = stored if stored else (None, None)
    explicit = opencode_model(model) if model else None
    if explicit:
        # The operator named the model: one attempt, no failover (D8).
        attempts = [_explicit_attempt(roster, agent_name, agent, explicit, check)]
    else:
        chosen = resolve_tier(
            roster, agent_name, agent, tier, passes=budget_passes(check)
        )
        attempts = (
            _opencode_attempts(
                roster, agent_name, agent, chosen, check, providers=(session_provider,)
            )
            if session_provider
            else _opencode_attempts(roster, agent_name, agent, chosen, check)
        )
    if session_provider is not None:
        # A session lives in one account's store; another provider cannot see
        # it. Pin the run to the provider that holds it.
        provider = attempts[0][1]
        if provider != session_provider:
            raise DelegationError(
                f"{agent_name}: the stored session lives in {session_provider}'s "
                f"account, and this run would use {provider}."
            )
    # Tools are the roster's allow-list; the gate plugin is what holds the
    # run. opencode run has no system-prompt flag: the delegation note, with
    # the mailbox and knowledge lines, leads the prompt instead.
    env_set = {
        SUMMONER_ENV: summoner_id(roster, Path.cwd()),
        **mailbox_env(agent_name, routine),
    }
    # Only delegate.py sets the routine; one inherited from a parent shell
    # must not widen an ordinary delegation's grants.
    if routine:
        env_set[ROUTINE_ENV] = routine
    if task:
        env_set[TASK_ENV] = task
    spec = RunSpec(
        prompt=f"{DELEGATION_NOTE}\n\n{prompt}",
        cwd=home,
        max_turns=agent["max_turns"],
        # The agent's tools plus the mailbox post and the knowledge CLI,
        # which every delegated run may reach.
        tools=run_tools(agent),
        add_dirs=tuple(granted_dirs(agent_name, routine)),
        read_dirs=read_paths(agent),
        resume=session_id,
        env_set=env_set,
        env_drop=(ROUTINE_ENV,),
    )
    failed = []
    for number, (resolution, provider, run_model, ran_on) in enumerate(attempts, 1):
        provider_block = agent_provider_block(roster, provider)
        account = account_dir(provider, agent["org"], ACCOUNTS_ROOT)
        config_file = prepare_account(
            account,
            INSTANCE_HOME,
            OPENCODE_PLUGIN_DIR,
            provider_block,
            INSTANCE.shared_config(),
            INSTANCE.opencode_websearch(),
        )
        logger.info(
            "Delegating to %s (opencode, model=%s, attempt %d/%d)",
            agent_name,
            ran_on,
            number,
            len(attempts),
        )
        if session_id is not None:
            # `--session` with an id the account no longer holds would start a
            # new session under that id, silently. Ask the account first.
            exists = session_exists(session_id, account, config_file, binary, home)
            if exists is False:
                raise DelegationError(
                    f"{agent_name}: the stored session {session_id} is gone from "
                    f"{provider}'s account; run fresh."
                )
            if exists is None:
                logger.warning(
                    "%s: could not confirm session %s before resuming",
                    agent_name,
                    session_id,
                )
        result = run_opencode(
            spec=spec,
            model=run_model,
            account=account,
            config_file=config_file,
            opencode_bin=binary,
            plugin_dir=OPENCODE_PLUGIN_DIR,
            delegated_env=DELEGATED_ENV,
            mounts=run_mounts(provider, account, spec),
        )
        error = None if result.ok else (result.subtype or "error")
        log_delegation(
            agent_name, result.session_id, bool(session_id), error, routine, ran_on,
            known=roster["agents"],
        )  # fmt: skip
        if result.session_id:
            save_session(agent_name, result.session_id, provider=provider)
        if result.subtype not in NOT_REACHED_MODEL:
            _record_spend(
                agent_name,
                agent["org"],
                provider,
                run_model,
                roster,
                result,
                resolution,
                task=task,
            )
        if result.ok:
            memory_save.save_run(
                state_paths.state_root(INSTANCE_HOME),
                memory_save.DEFAULT_OPT,
                agent["org"],
                agent_name,
                ledger.task_key(task),
                result.text,
            )
            return f"{result_header(agent_name, result, resolution)}\n{result.text}"
        detail = failure_text(result)
        summary = failure_summary(detail)
        failed.append(
            f"{ran_on}: {result.subtype}" + (f": {summary}" if summary else "")
        )
        if result.subtype not in RETRYABLE_PROVIDER_FAILURES:
            reason = "; ".join(p for p in (result.text, error_summary(result)) if p)
            raise DelegationError(f"{agent_name} failed ({result.subtype}): {reason}")
        verdict = classify_provider_error(detail)
        logger.info(
            "%s failed on %s (%s); error class %s; detail: %s", agent_name, ran_on,
            result.subtype, verdict, summary or "none",
        )  # fmt: skip
        hint = login_hint(detail, provider, agent["org"])
        if hint:
            logger.warning("%s: %s", agent_name, hint)
        if verdict == STOP:
            raise DelegationError(
                f"{agent_name} failed on {ran_on} ({result.subtype}, no other "
                f"provider would help): {summary}"
            )
        if number < len(attempts):
            logger.warning(
                "%s failed on %s (%s, %s); trying the next provider",
                agent_name,
                ran_on,
                result.subtype,
                verdict,
            )
    raise DelegationError(
        f"{agent_name} failed on every provider ({'; '.join(failed)})."
    )


def classify_provider_error(text: str) -> str:
    """Whether another provider could succeed where this error failed.

    Args:
        text: the failed run's error text.

    Returns:
        "stop" for context length, invalid request or content policy;
        "failover" for quota, billing, auth, rate limit, overload or
        unavailability; "unknown" for anything else.
    """
    # A rate limit reads like a context error ("too many tokens per minute")
    # but is the one provider's: it fails over before any stop is read.
    if _RATE_LIMIT.search(text):
        return FAILOVER
    if _STOP_SPECIFIC.search(text):
        return STOP
    codes = {int(code) for code in _STATUS.findall(text)}
    if _FAILOVER_TEXT.search(text) or any(
        code in (401, 402, 403, 429) or code >= 500 for code in codes
    ):
        return FAILOVER
    if _STOP_REQUEST.search(text) or 400 in codes:
        return STOP
    return UNKNOWN


DETAIL_CHARS = 300
_SECRET_TEXT = re.compile(
    r"(sk-[A-Za-z0-9_-]{8,}|ghp_[A-Za-z0-9]{8,}|gh[os]_[A-Za-z0-9]{8,}|"
    r"(?i:bearer)\s+[A-Za-z0-9._~+/=-]{8,}|"
    r"(?i:(?:api[_-]?key|token|secret|password)[\"']?\s*[:=]\s*)[^\s,;\"']+)"
)


def failure_summary(detail: str, limit: int = DETAIL_CHARS) -> str:
    """The first `limit` characters of a failure text, on one line, secrets masked.

    Args:
        detail: what `failure_text` returned.
        limit: the most characters kept.
    """
    flat = " ".join(detail.split())
    masked = _SECRET_TEXT.sub("[redacted]", flat)
    return masked[:limit] + ("..." if len(masked) > limit else "")


def error_summary(result) -> str:
    """What the provider itself said, without the model's reply."""
    said = (result.error_detail, result.stderr_tail)
    return failure_summary("\n".join(part for part in said if part))


_LOGIN_TEXT = re.compile(
    r"authentication fail|invalid api key|unauthori[sz]ed|model unavailable|"
    r"not logged in|no credentials",
    re.IGNORECASE,
)


def login_hint(detail: str, provider: str, org: str) -> str:
    """One line naming the account to log in when the error reads like a login.

    Args:
        detail: what `failure_text` returned.
        provider: the provider the run used.
        org: the agent's organization.

    Returns:
        A hint, or "" when the text does not look like a missing login.
    """
    if provider == "subscription" or not _LOGIN_TEXT.search(detail):
        return ""
    return (
        f"the {provider}-{org} account may have no valid login "
        f"(the operator runs: python3 bin/oc_auth.py --account {provider} --org {org})"
    )


def failure_text(result) -> str:
    """The text a failed run's error class is read from.

    The error event and stderr; the reply text only when there was no error
    event, since a partial answer is the model's own words.
    """
    parts = [result.error_detail, result.stderr_tail]
    if not result.error_detail:
        parts.append(result.text)
    return "\n".join(part for part in parts if part)


def _explicit_attempt(
    roster: dict, agent_name: str, agent: dict, explicit: str, check
) -> tuple[Resolution, str, str, str]:
    """The one attempt an operator-named model makes.

    Raises:
        DelegationError: its provider is outside the org's list or the agent's
            reach, or it is at its monthly limit.
    """
    chosen = resolve_model(
        roster,
        agent.get("org"),
        tier_of(agent, None),
        explicit,
        providers=reachable_providers(agent),
    )
    if not chosen.ok:
        raise DelegationError(f"{agent_name}: {chosen.reason}")
    refusal = check(chosen.provider, chosen.full_model)
    if refusal:
        raise DelegationError(f"{agent_name}: {refusal}")
    return (chosen, chosen.provider, chosen.full_model, chosen.label())


def _opencode_attempts(
    roster: dict,
    agent_name: str,
    agent: dict,
    chosen: Resolution | None,
    check,
    providers: tuple[str, ...] | None = None,
) -> list[tuple[Resolution | None, str, str, str]]:
    """Return the (resolution, provider, model, label) attempts, in order.

    One attempt per provider, in the agent's order, each after the budget
    veto. A roster with no tiers keeps the agent's own provider and model and
    makes a single attempt.

    Args:
        providers: the only provider this run may use, or None for every one
            the agent can reach. A resume names the provider that holds the
            session, because another account cannot see its store.
    """
    allowed = providers if providers is not None else reachable_providers(agent)
    if providers is not None:
        listed = org_providers(roster, agent.get("org")) or []
        for provider in providers:
            if provider not in listed:
                raise DelegationError(
                    f"{agent_name}: {provider} is not in org {agent.get('org')}'s "
                    f"provider list ({', '.join(listed) or 'empty'})."
                )
        reachable = reachable_providers(agent)
        if reachable is not None:
            missing = [p for p in providers if p not in set(reachable)]
            if missing:
                raise DelegationError(
                    f"{agent_name}: {', '.join(missing)} is not reachable for this "
                    f"agent; it reaches {', '.join(reachable)}."
                )
    if chosen is None:
        # No tiers in this roster: the agent's own provider and model, and a
        # provider at its monthly limit is refused rather than rerouted.
        provider, model = agent.get("provider"), agent.get("model")
        if providers is not None and provider not in providers:
            raise DelegationError(
                f"{agent_name}: this run may only use {', '.join(providers)}, "
                f"and the agent's own model runs on {provider}."
            )
        if not provider or not model:
            raise DelegationError(
                f"{agent_name} runs on opencode with no model and the roster "
                "has no tiers to choose one."
            )
        refusal = check(provider, model)
        if refusal:
            raise DelegationError(f"{agent_name}: {refusal}")
        return [(None, provider, model, f"{provider}/-/{model}")]
    attempts = []
    seen = set()
    for candidate in candidates(roster, agent["org"], chosen.tier, allowed):
        if candidate.provider in seen:
            continue
        seen.add(candidate.provider)
        model = candidate.full_model
        refusal = check(candidate.provider, model)
        if refusal:
            logger.info("%s: skipping %s: %s", agent_name, candidate.label(), refusal)
            continue
        attempts.append((candidate, candidate.provider, model, candidate.label()))
        if len(attempts) == MAX_PROVIDER_ATTEMPTS:
            break
    if not attempts:
        raise DelegationError(
            f"{agent_name}: no {chosen.tier} model is left to try for this agent."
        )
    return attempts


def _record_spend(
    agent_name: str,
    org: str,
    provider: str,
    model: str,
    roster: dict,
    result,
    chosen: Resolution | None,
    task: str | None = None,
) -> None:
    # Failed runs that reached the model are ledgered too: they may have
    # spent tokens. cost_usd is kept only when the model has a price.
    priced = price_of(roster, provider, model) is not None
    entry = ledger.make_entry(
        agent_name,
        org,
        provider,
        model,
        result.session_id,
        result.turns,
        result.cost_usd,
        priced,
        datetime.now(INSTANCE.timezone()),
        tier=chosen.tier if chosen else None,
        task=task,
        known=roster["agents"],
    )
    ledger.append(LEDGER_PATH, entry, INSTANCE.timezone())


USAGE = (
    'Usage: delegate.py <agent> "<prompt>" [--resume] [--model <alias>] '
    "[--tier smart|standard|fast] [--task task-N]"
)


def main(argv: list) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    args = [arg for arg in argv if arg != "--resume"]
    model = None
    tier = None
    task = None
    for flag in ("--model", "--tier", "--task"):
        if flag not in args:
            continue
        at = args.index(flag)
        if at + 1 >= len(args):
            logger.error(USAGE)
            return 2
        if flag == "--model":
            model = args[at + 1]
        elif flag == "--tier":
            tier = args[at + 1]
        else:
            task = args[at + 1]
        del args[at : at + 2]
    if len(args) != 2:
        logger.error(USAGE)
        return 2
    try:
        reply = delegate(
            args[0],
            args[1],
            resume="--resume" in argv,
            model=model,
            tier=tier,
            task=task,
        )
        sys.stdout.write(reply + "\n")
    except DelegationError as exc:
        logger.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
