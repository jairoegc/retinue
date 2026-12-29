# ----------------------------------------------------------------------------
#  FILE     devtask.py
#  PURPOSE  Hand a feature to a recruited repo's developer, and clean up.
#  PART OF  retinue
#  CREATED  2026-10-19
# ----------------------------------------------------------------------------
#  WHY      Feature work is long, writes code, and needs the operator now
#           and then: a session on the OpenCode server in its own worktree
#           fits; a turn-capped headless delegation does not.
#  READ     The task's session runs on the OpenCode server: the worktree sits
#           under the org folder, so the org root's config and rules apply,
#           and the server's plugin is the gate. Nothing is written into the
#           worktree.
#  GOTCHA   A Copilot task has no session to follow or resume: it blocks until
#           done. Its gate hooks live in the worktree's git-excluded
#           .claude/settings.local.json, loaded only because the run trusts
#           the folder (COPILOT_ALLOW_ALL).
#  GOTCHA   Never deletes an unmerged branch. --discard removes only the
#           worktree, and only when the orchestrator was told to.
# ----------------------------------------------------------------------------
"""Dev tasks: one worktree, branch and session per feature.

The session runs on the OpenCode server, or headless on Copilot with
`--provider copilot`.

Usage:
    python3 bin/devtask.py start <agent> "<title>" "<task>" <branch>
        [--provider copilot] [--tier smart|standard|fast]
        # copilot runs headless and blocks; --tier is for server tasks
    python3 bin/devtask.py reopen <task>
    python3 bin/devtask.py list
    python3 bin/devtask.py close <task> [--discard]

<task> ids look like <repo>:<branch>, as `list` prints them.
"""

import argparse
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

import doctor
import notify
import onboarding
import state_paths
import workflow
from runtime import (
    DELEGATED_ENV,
    GATE_SETTINGS,
    INSTANCE,
    INSTANCE_HOME,
    DelegationError,
)
from spawn import (
    check_roster_agent,
    checked_opencode_choice,
    defuse_approvals,
    live_sessions,
    open_opencode_session,
    record,
    session_name,
)

logger = logging.getLogger("devtask")

TASKS_PATH = state_paths.state_path(INSTANCE_HOME, "devtasks.json")

COPILOT_BIN = "copilot"
# The CLI refuses a cap under 30 credits. 200 is a first guess, not a
# measurement: tune it after the first real tasks.
COPILOT_TASK_MAX_CREDITS = 200
COPILOT_TASK_TIMEOUT_SECONDS = 3600
NANO_AIU = 1_000_000_000


class DevTaskError(Exception):
    """A dev task that must not start or close."""


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=check
    )


def load_tasks() -> dict:
    return json.loads(TASKS_PATH.read_text()) if TASKS_PATH.exists() else {}


def save_tasks(tasks: dict) -> None:
    TASKS_PATH.parent.mkdir(parents=True, exist_ok=True)
    TASKS_PATH.write_text(json.dumps(tasks, indent=2, ensure_ascii=False) + "\n")


# --[ 1. worktree and branch ]------------------------------------------------
#
# One worktree per feature, next to the repo, so the operator's own checkout
# and every other task stay untouched.


def worktree_path(repo: Path, branch: str) -> Path:
    return repo.parent / f".wt-{repo.name}-{branch}"


def base_branch(instance_data: dict, org: str, repo: Path) -> str:
    declared = instance_data.get("orgs", {}).get(org, {}).get("base_branch")
    if declared:
        return declared
    return git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()


def fresh_base(repo: Path, base: str) -> str:
    """Return the ref a task should branch from: origin/<base> when it exists.

    The local base branch lags origin whenever PRs merged elsewhere, and a task
    cut from it starts without them.
    """
    if git(repo, "fetch", "-q", "origin", base, check=False).returncode:
        logger.warning("Could not fetch origin/%s; its last known state is used", base)
    remote = f"origin/{base}"
    found = git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/{remote}",
                check=False)  # fmt: skip
    return remote if found.returncode == 0 else base


def check_item(item: str, branch: str, instance_data: dict, org: str) -> None:
    """A task's item key must be one of the org's and part of its branch."""
    record = instance_data.get("orgs", {}).get(org) or {}
    teams = (record.get("tracker") or {}).get("teams") or None
    try:
        workflow.check_key(item, teams)
    except workflow.WorkflowError as exc:
        raise DevTaskError(str(exc)) from exc
    if f"-{item}-" not in branch:
        raise DevTaskError(f"branch {branch!r} must be <type>-{item}-<slug>")


def record_item(task_id: str, item: str) -> None:
    tasks = load_tasks()
    tasks[task_id]["item"] = item
    save_tasks(tasks)


def check_branch_free(repo: Path, branch: str) -> None:
    if git(repo, "check-ref-format", "--branch", branch, check=False).returncode:
        raise DevTaskError(f"{branch!r} is not a valid branch name.")
    if git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}",
           check=False).returncode == 0:  # fmt: skip
        raise DevTaskError(f"Branch {branch} already exists in {repo}.")
    if worktree_path(repo, branch).exists():
        raise DevTaskError(f"{worktree_path(repo, branch)} already exists.")


def create_worktree(repo: Path, branch: str, base: str) -> Path:
    check_branch_free(repo, branch)
    path = worktree_path(repo, branch)
    git(repo, "worktree", "add", "-q", "--no-track", "-b", branch, str(path), base)
    return path


# --[ 2. start ]--------------------------------------------------------------


def org_onboarding(instance_data: dict, org: str):
    """The org's onboarding record, refusing one never asked or still old.

    Raises:
        DevTaskError: never asked, or the old `lifecycle` record.
    """
    try:
        value = onboarding.status(instance_data, org)
    except onboarding.OnboardingError as exc:
        raise DevTaskError(str(exc)) from exc
    if value == onboarding.NOT_ASKED:
        raise DevTaskError(
            f"The onboarding of org {org} was never asked; ask the operator and "
            "record it with recruit.py --onboarding first."
        )
    return value


def start(
    agent_id: str,
    agent: dict,
    title: str,
    task: str,
    branch: str,
    instance_data: dict,
    tier: str | None = None,
) -> str:
    """Open a dev task and return its id (`<repo>:<branch>`).

    Args:
        agent_id: roster id of the recruited developer.
        agent: that agent's roster record.
        title: the operator's title for the session.
        task: the work, as the developer should read it.
        branch: the branch the org's rules name.
        instance_data: the instance's own data (orgs, onboarding).
        tier: `smart`, `standard` or `fast` for this session only.

    Raises:
        DevTaskError: not a developer, onboarding never asked, no model for
            the tier, or the branch or worktree is taken.
    """
    if not INSTANCE.role_flag(agent, "devtask"):
        raise DevTaskError(f"{agent_id} is not a recruited developer.")
    org = agent["org"]
    org_record = org_onboarding(instance_data, org)
    repo = Path(agent["home"]).expanduser()
    # Every refusal of the server path comes before the worktree exists.
    server = server_address()
    provider, model = server_model(agent_id, agent, tier)
    base = fresh_base(repo, base_branch(instance_data, org, repo))
    path = create_worktree(repo, branch, base)

    task_id = f"{repo.name}:{branch}"
    prompt = INSTANCE.prompt(
        "dev-task",
        agent=agent_id, repo=repo.name, org=org, branch=branch, base=base,
        title=title, task=task, onboarding=onboarding.prompt_line(org_record),
        **notify_fields(task_id, agent_id),
    )  # fmt: skip
    session_id = open_server_task(
        agent_id, agent, title, prompt, path, server, provider, model
    )
    extra = {"harness": "opencode", "task": task}

    tasks = load_tasks()
    tasks[task_id] = {
        "agent": agent_id, "title": title, "repo": str(repo), "branch": branch,
        "base": base, "worktree": str(path), "session_id": session_id,
        "state": "open", "opened_at": time.time(), **extra,
    }  # fmt: skip
    save_tasks(tasks)
    return task_id


# --[ 2a. on the OpenCode server ]---------------------------------------------
#
# The task opens through spawn's OpenCode path, in the worktree: the server's
# plugin is the gate, the org root's config and rules apply because the
# worktree sits under the org folder, and nothing is written into it. The
# session is booked in spawned.json with its provider and model, so its spend
# is priced and `spawn.py close` can end it.


def notify_fields(task_id: str, agent_id: str) -> dict:
    """The dev-task prompt's $notify_done and $notify_blocked commands.

    The session's last action (self-notify D4): only it knows when it is done.
    `info` for done, `action` for blocked (dev-tasks spec). The notifier by its
    absolute path: the worktree has no `bin`. Pointers only; the notifier's
    org rule would drop company text anyway.
    """
    pointers = {"kind": "devtask", "id": task_id, "agent": agent_id}
    return {
        "notify_done": notify.prompt_command("info", verdict="done", **pointers),
        "notify_blocked": notify.prompt_command(
            "action", verdict="blocked", **pointers
        ),
    }


def server_address() -> str:
    """The installed server's URL.

    Raises:
        DevTaskError: no OpenCode server is installed.
    """
    import oc_service  # only the server path needs the client

    url = oc_service.session_host()
    if url is None:
        raise DevTaskError("No OpenCode server is installed; the task cannot open.")
    return url


def server_model(agent_id: str, agent: dict, tier: str | None) -> tuple[str, str]:
    """(provider, model) the task's server session runs, after every refusal.

    Raises:
        DevTaskError: the provider policy, the tier or the monthly limit refuse.
    """
    roster = INSTANCE.roster
    try:
        check_roster_agent(roster, agent_id)
        return checked_opencode_choice(roster, agent_id, agent, tier)
    except DelegationError as exc:
        raise DevTaskError(str(exc)) from exc


def open_server_task(
    agent_id: str, agent: dict, title: str, prompt: str, worktree: Path,
    server: str, provider: str, model: str,
) -> str:  # fmt: skip
    """Open the task's session on the server in its worktree; return its id.

    Raises:
        DevTaskError: the server did not open the session.
    """
    # The prompt carries the orchestrator's words, and a root session's first
    # message reads as the operator's: only the operator approves.
    try:
        session_id = open_opencode_session(
            agent, agent_id, worktree, title, defuse_approvals(prompt), server,
            model=model,
        )  # fmt: skip
        record(
            session_id, session_name(agent_id, title), str(worktree), provider,
            model, agent=agent_id, org=agent.get("org", ""),
        )  # fmt: skip
    except DelegationError as exc:
        raise DevTaskError(f"{agent_id}: {exc}") from exc
    return session_id


def server_holds(session_id: str) -> bool:
    """Whether the server still lists the session.

    Raises:
        DevTaskError: no server, or its session list could not be read: a
            guess either way would open a duplicate or lose the task.
    """
    import oc_service

    client = oc_service.server_client()
    if client is None:
        raise DevTaskError("No OpenCode server is installed; the task cannot reopen.")
    try:
        sessions = client.list_sessions()
    except RuntimeError as exc:
        raise DevTaskError(
            f"The OpenCode server's sessions are unreadable: {exc}"
        ) from exc
    return any(s.get("id") == session_id for s in sessions)


# --[ 2b. start on Copilot ]---------------------------------------------------
#
# Headless and blocking: a Copilot task has no session to follow, so it runs
# to its end and the caller gets the report. The gate reaches it through the
# worktree: Copilot loads hooks only from a trusted folder, and reads them
# from `.claude/settings.local.json`.


def gate_hooks() -> dict:
    hooks = json.loads(GATE_SETTINGS.expanduser().read_text()).get("hooks")
    if not hooks:
        raise DevTaskError(f"{GATE_SETTINGS} defines no hooks; the gate cannot load.")
    return hooks


def install_gate_hooks(worktree: Path, hooks: dict) -> None:
    settings = worktree / ".claude/settings.local.json"
    settings.parent.mkdir(exist_ok=True)
    settings.write_text(json.dumps({"hooks": hooks}, indent=2) + "\n")
    exclude = git(worktree, "rev-parse", "--git-path", "info/exclude").stdout.strip()
    exclude_path = worktree / exclude
    entry = ".claude/settings.local.json"
    current = exclude_path.read_text() if exclude_path.exists() else ""
    if entry not in current.splitlines():
        exclude_path.parent.mkdir(parents=True, exist_ok=True)
        exclude_path.write_text(current + ("\n" if current else "") + entry + "\n")


def copilot_command(prompt: str) -> list:
    return [
        COPILOT_BIN,
        "-p",
        prompt,
        "--deny-tool=shell(git push)",
        "--no-ask-user",
        "--no-color",
        "--output-format",
        "json",
        "--max-ai-credits",
        str(COPILOT_TASK_MAX_CREDITS),
    ]


def run_copilot_process(
    command: list, cwd: Path, env: dict
) -> subprocess.CompletedProcess:
    return subprocess.run(
        command, cwd=cwd, env=env, capture_output=True, text=True, check=False,
        timeout=COPILOT_TASK_TIMEOUT_SECONDS,
    )  # fmt: skip


def parse_copilot_result(stdout: str) -> tuple[str, float]:
    """Return (final answer, AI credits) from Copilot's JSON event stream."""
    answer, nano_aiu = "", 0
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        data = event.get("data") or {}
        if event.get("type") == "assistant.message" and data.get("content"):
            answer = data["content"]
        if event.get("type") == "session.usage_checkpoint":
            nano_aiu = data.get("totalNanoAiu", nano_aiu)
    return answer, nano_aiu / NANO_AIU


def copilot_report(repo: Path, base: str, branch: str, answer: str, credits: float):
    commits = git(repo, "log", "--oneline", f"{base}..{branch}").stdout.strip()
    stat = git(repo, "diff", "--stat", f"{base}...{branch}").stdout.strip()
    return (
        f"[copilot] {credits:.2f} credits\n\nCommits on {branch}:\n"
        f"{commits or '(none)'}\n\n{stat}\n\n{answer}"
    )


def start_copilot(
    agent_id: str, agent: dict, title: str, task: str, branch: str,
    instance_data: dict, org_providers: dict,
) -> tuple[str, str]:  # fmt: skip
    """Run a dev task on Copilot to its end and return (task id, report).

    Raises:
        DevTaskError: not a developer, onboarding never asked, org that does
            not list copilot, the gate's hooks unavailable, the branch or
            worktree taken, or the run failed (the worktree and task are then
            kept).
    """
    if not INSTANCE.role_flag(agent, "devtask"):
        raise DevTaskError(f"{agent_id} is not a recruited developer.")
    org = agent["org"]
    org_record = org_onboarding(instance_data, org)
    if "copilot" not in (org_providers.get(org) or []):
        raise DevTaskError(f"The provider list for org {org} does not include copilot.")
    hooks = gate_hooks()
    repo = Path(agent["home"]).expanduser()
    base = fresh_base(repo, base_branch(instance_data, org, repo))
    path = create_worktree(repo, branch, base)
    install_gate_hooks(path, hooks)

    prompt = INSTANCE.prompt(
        "dev-task-copilot",
        agent=agent_id, repo=repo.name, org=org, branch=branch, base=base,
        title=title, task=task, onboarding=onboarding.prompt_line(org_record),
    )  # fmt: skip
    task_id = f"{repo.name}:{branch}"
    tasks = load_tasks()
    tasks[task_id] = {
        "agent": agent_id, "title": title, "repo": str(repo), "branch": branch,
        "base": base, "worktree": str(path), "session_id": None,
        "provider": "copilot", "state": "open", "opened_at": time.time(),
    }  # fmt: skip
    save_tasks(tasks)

    # Delegated: the gate then refuses external writes outright, since a
    # headless run can't wait for an approval. ALLOW_ALL trusts the folder so
    # the hooks load; the gate and --deny-tool are the fence.
    env = {
        **os.environ,
        "COPILOT_ALLOW_ALL": "true",
        DELEGATED_ENV: "1",
        "CLAUDE_PROJECT_DIR": str(path),
    }
    try:
        done = run_copilot_process(copilot_command(prompt), path, env)
    except subprocess.TimeoutExpired as exc:
        raise DevTaskError(f"{task_id} timed out; its worktree is kept.") from exc
    answer, credits = parse_copilot_result(done.stdout)
    if not answer:
        raise DevTaskError(
            f"Copilot failed on {task_id} (exit {done.returncode}): "
            f"{done.stderr.strip()[-500:]}; its worktree is kept."
        )
    tasks = load_tasks()
    tasks[task_id]["credits"] = credits
    save_tasks(tasks)
    return task_id, copilot_report(repo, base, branch, answer, credits)


REOPEN_NOTE = (
    "Reopened task. Its earlier session {session} is gone; the work so far is "
    "on this branch: read `git log {base}..HEAD` and `git status` first."
)


def reopen_on_server(task_id: str, tasks: dict, entry: dict, worktree: Path) -> str:
    """Continue the task's server session, or open a new one in its worktree.

    A session the server still holds is the task: it is returned as is, and
    the operator continues it there. A new one starts from the dev-task prompt,
    told that the branch already holds the work.
    """
    if server_holds(entry["session_id"]):
        logger.info(
            "%s: session %s is still on the server", task_id, entry["session_id"]
        )
        return entry["session_id"]
    server = server_address()
    agent_id = entry["agent"]
    agent = INSTANCE.agent(agent_id)
    provider, model = server_model(agent_id, agent, None)
    org = agent["org"]
    # The task already started: a record never asked reads as none here.
    try:
        org_record = onboarding.status(INSTANCE.data, org)
    except onboarding.OnboardingError as exc:
        raise DevTaskError(str(exc)) from exc
    prompt = INSTANCE.prompt(
        "dev-task",
        agent=agent_id, repo=Path(entry["repo"]).name, org=org,
        branch=entry["branch"], base=entry["base"], title=entry["title"],
        task=entry.get("task") or entry["title"],
        onboarding=onboarding.prompt_line(org_record),
        **notify_fields(task_id, agent_id),
    )  # fmt: skip
    note = REOPEN_NOTE.format(session=entry["session_id"], base=entry["base"])
    session_id = open_server_task(
        agent_id, agent, entry["title"], f"{note}\n\n{prompt}", worktree,
        server, provider, model,
    )  # fmt: skip
    entry["session_id"] = session_id
    save_tasks(tasks)
    return session_id


def reopen(task_id: str) -> str:
    """Resume a task's recorded session in its worktree; record the new id.

    A server task continues its session while the server holds it, and
    otherwise opens a new one in the same worktree.

    Raises:
        DevTaskError: unknown or closed task, or its worktree is gone.
    """
    tasks = load_tasks()
    entry = tasks.get(task_id)
    if entry is None:
        raise DevTaskError(f"No task {task_id}. Tasks: {', '.join(tasks) or 'none'}")
    if entry["state"] != "open":
        raise DevTaskError(f"{task_id} is closed; start a new task instead.")
    if entry.get("provider") == "copilot":
        raise DevTaskError(f"{task_id} ran on Copilot, which has no session to resume.")
    worktree = Path(entry["worktree"])
    if not worktree.is_dir():
        raise DevTaskError(f"{task_id}'s worktree {worktree} is gone.")
    # A task opened before the cutover recorded a Claude session the server
    # never holds: it reopens as a new server session in the same worktree.
    entry["harness"] = "opencode"
    return reopen_on_server(task_id, tasks, entry, worktree)


# --[ 3. list and close ]-----------------------------------------------------


def branch_exists(repo: Path, branch: str) -> bool:
    ref = f"refs/heads/{branch}"
    return (
        git(repo, "rev-parse", "--verify", "--quiet", ref, check=False).returncode == 0
    )


def unmerged_commits(repo: Path, branch: str, base: str) -> list:
    # A branch deleted by hand leaves nothing unmerged and nothing to lose.
    if not branch_exists(repo, branch):
        return []
    log = git(repo, "log", "--oneline", f"{base}..{branch}").stdout.strip()
    return log.splitlines() if log else []


def describe(tasks: dict, live: dict) -> list:
    lines = []
    for task_id, entry in tasks.items():
        if entry["state"] != "open":
            continue
        status = live.get(entry.get("session_id"), {}).get("status", "gone")
        if entry.get("provider") == "copilot":
            status = "copilot"
        ahead = len(
            unmerged_commits(Path(entry["repo"]), entry["branch"], entry["base"])
        )
        lines.append(
            f"{task_id}  {status:6}  {ahead} ahead of {entry['base']}  "
            f"{entry.get('item', 'no item')}  {entry['title']}"
        )
    return lines


def close(task_id: str, discard: bool) -> None:
    """Remove a task's worktree; its branch too, only once merged.

    Raises:
        DevTaskError: unknown task, or unmerged work and no --discard.
    """
    tasks = load_tasks()
    entry = tasks.get(task_id)
    if entry is None:
        raise DevTaskError(f"No task {task_id}. Tasks: {', '.join(tasks) or 'none'}")
    repo, branch = Path(entry["repo"]), entry["branch"]
    commits = unmerged_commits(repo, branch, entry["base"])
    worktree = Path(entry["worktree"])
    dirty = worktree.exists() and git(worktree, "status", "--porcelain").stdout.strip()
    if not discard:
        if dirty:
            raise DevTaskError(
                f"{worktree} has uncommitted changes. Commit them, or close "
                "with --discard."
            )
        if commits:
            raise DevTaskError(
                f"{branch} has commits not in {entry['base']}: "
                + "; ".join(commits)
                + ". Merge first, or close with --discard."
            )
    if worktree.exists():
        git(repo, "worktree", "remove", "--force", str(worktree))
    # A discarded branch stays: losing a worktree is recoverable from it.
    if not discard and branch_exists(repo, branch):
        git(repo, "branch", "-d", branch)
    entry.update(state="closed", closed_at=time.time(), discarded=discard)
    save_tasks(tasks)


def main(argv: list) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="devtask.py")
    sub = parser.add_subparsers(dest="action", required=True)
    start_p = sub.add_parser("start")
    for name in ("agent", "title", "task", "branch"):
        start_p.add_argument(name)
    start_p.add_argument("--item", help="work item key, part of the branch name")
    start_p.add_argument("--provider", choices=("copilot",))
    start_p.add_argument("--tier")
    sub.add_parser("reopen").add_argument("task")
    sub.add_parser("list")
    close_p = sub.add_parser("close")
    close_p.add_argument("task")
    close_p.add_argument("--discard", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.action == "start":
            agent = INSTANCE.agent(args.agent)
            if args.item:
                check_item(args.item, args.branch, INSTANCE.data, agent["org"])
            if args.provider == "copilot":
                if args.tier:
                    raise DevTaskError(
                        "Copilot picks its own model; --tier applies to "
                        "server tasks only."
                    )
                org_providers = INSTANCE.roster.get("org_providers", {})
                task_id, report = start_copilot(
                    args.agent, agent, args.title, args.task, args.branch,
                    INSTANCE.data, org_providers,
                )  # fmt: skip
                sys.stdout.write(f"{task_id}\n{report}\n")
            else:
                task_id = start(
                    args.agent, agent, args.title, args.task, args.branch,
                    INSTANCE.data, tier=args.tier,
                )  # fmt: skip
                sys.stdout.write(f"{task_id}\n")
            if args.item:
                record_item(task_id, args.item)
            if (
                doctor.post_check(["devtasks", "gate"], agent=args.agent)
                == doctor.RED_EXIT
            ):
                return 1
        elif args.action == "reopen":
            sys.stdout.write(f"{reopen(args.task)}\n")
        elif args.action == "list":
            sys.stdout.write("\n".join(describe(load_tasks(), live_sessions())) + "\n")
        else:
            close(args.task, args.discard)
            logger.info("Closed %s", args.task)
    except DevTaskError as exc:
        logger.error("%s", exc)
        return 1
    except subprocess.CalledProcessError as exc:
        logger.error("git failed: %s", (exc.stderr or "").strip())
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
