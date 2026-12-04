from pathlib import Path

from .core import AMBER, GREEN, RED, Context, Result, read_json, state_root


def check_schedule(ctx: Context) -> list:
    jobs = read_json(state_root(ctx) / "schedule.json", {}).get("jobs", {})
    prefix = ctx.loaded.unit_prefix()
    results = []
    for job_id in jobs:
        timer = f"{prefix}-{job_id}.timer"
        if not (ctx.unit_dir / timer).exists():
            results.append(Result(
                "schedule", RED, f"job {job_id} has no timer {timer}",
                fix=f"remove and re-add job {job_id} with bin/schedule.py",
            ))  # fmt: skip
            continue
        _, enabled = ctx.run(["systemctl", "--user", "is-enabled", timer])
        if enabled == "enabled":
            results.append(Result("schedule", GREEN, f"job {job_id}: {timer} enabled"))
        else:
            results.append(Result(
                "schedule", RED, f"{timer} is {enabled}",
                fix=f"systemctl --user enable --now {timer}", fix_safe=True,
            ))  # fmt: skip
    known = {f"{prefix}-{job_id}.timer" for job_id in jobs}
    for path in sorted(ctx.unit_dir.glob(f"{prefix}-*.timer")):
        if path.name not in known:
            results.append(Result(
                "schedule", AMBER, f"orphan timer {path.name} has no job",
                fix=f"systemctl --user disable --now {path.name} && rm {path}",
            ))  # fmt: skip
    return results or [Result("schedule", GREEN, "no scheduled jobs")]


def check_devtasks(ctx: Context) -> list:
    tasks = read_json(state_root(ctx) / "devtasks.json", {})
    open_tasks = {k: v for k, v in tasks.items() if v.get("state") == "open"}
    if not open_tasks:
        return [Result("devtasks", GREEN, "no open dev tasks")]
    live = ctx.live_sessions()
    results = []
    for task_id, task in open_tasks.items():
        if not Path(task["worktree"]).exists():
            results.append(Result(
                "devtasks", RED, f"{task_id}: worktree {task['worktree']} is gone",
                fix=f"python3 bin/devtask.py close {task_id} --discard",
                agent=task.get("agent"),
            ))  # fmt: skip
        elif task.get("session_id") not in live:
            results.append(Result(
                "devtasks", AMBER, f"{task_id}: session closed, worktree kept",
                fix=f"bin/devtask.py reopen {task_id}, or close it",
                agent=task.get("agent"),
            ))  # fmt: skip
        else:
            results.append(Result(
                "devtasks", GREEN, f"{task_id}: running", agent=task.get("agent")
            ))  # fmt: skip
    return results
