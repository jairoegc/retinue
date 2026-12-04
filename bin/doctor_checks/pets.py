import json
import time
from pathlib import Path

from .core import AMBER, GREEN, Context, Result

# The pulse left the engine (pets-standalone): the pets repo owns its unit, and
# its name is the pets repo's, not `product.unit()`'s.
PULSE_UNIT = "retinue-pets-pulse.service"

PULSE_HEALTH_URL = "http://127.0.0.1:47811/health"

PULSE_CPU_BUDGET = 0.03

# The annotator's file (retinue's `annotate.py`): written on the spend tick and
# on demand, dropped by the pulse once `written_at` plus `ttl` has passed.
ANNOTATIONS_NAME = "annotations.json"


def over_cpu_budget(cpu) -> bool:
    return (
        isinstance(cpu, (int, float))
        and not isinstance(cpu, bool)
        and (cpu > PULSE_CPU_BUDGET)
    )


def annotator_problem(path: Path, now: float) -> str | None:
    """None when the annotations are fresh, else why the annotator is quiet."""
    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError):
        return "no annotations file (is the heartbeat running?)"
    try:
        expires = float(doc["written_at"]) + float(doc["ttl"])
    except (KeyError, TypeError, ValueError):
        return "the annotations file is unreadable"
    if now > expires:
        return "annotations are stale (the spend tick stopped)"
    return None


def check_pets(ctx: Context) -> list:
    if not (ctx.unit_dir / PULSE_UNIT).exists():
        return [Result("pets", GREEN, "pets not installed")]
    restart = f"systemctl --user restart {PULSE_UNIT}"
    code, _ = ctx.run(["systemctl", "--user", "is-active", PULSE_UNIT])
    if code != 0:
        return [Result("pets", AMBER, f"{PULSE_UNIT} is not active",
                       fix=restart, fix_safe=True)]  # fmt: skip
    code, body = ctx.run(["curl", "-s", "-m", "2", PULSE_HEALTH_URL])
    if code != 0 or '"ok": true' not in body:
        return [Result("pets", AMBER, "pulse is active but does not answer",
                       fix=restart, fix_safe=True)]  # fmt: skip
    # A source that fails upstream leaves the other pets working and the room
    # half-empty, and a server with no status route leaves OpenCode pets
    # estimated: say so instead of showing a green pulse over a quiet room.
    try:
        health = json.loads(body)
    except ValueError:
        health = {}
    # The doctor judges the pulse only, never the overlay or its repo. A
    # /health with no contract version is a process older than the engine.
    version = health.get("version")
    if not isinstance(version, int) or isinstance(version, bool):
        return [Result("pets", AMBER,
                       "pulse answers but publishes no contract version "
                       "(started before the engine was updated)",
                       fix=restart, fix_safe=True)]  # fmt: skip
    error = (health.get("opencode") or {}).get("error") or ""
    if error:
        return [Result("pets", AMBER, f"pulse is up but its OpenCode read is degraded: {error}",
                       fix=restart, fix_safe=True)]  # fmt: skip
    cpu = health.get("cpu")
    if over_cpu_budget(cpu):
        return [Result(
            "pets", AMBER,
            f"pulse is over its CPU budget: {cpu:.3f} of one core "
            f"(budget {PULSE_CPU_BUDGET:.2f})",
            fix=restart, fix_safe=True,
        )]  # fmt: skip
    results = [Result("pets", GREEN,
                      f"pulse answering on 127.0.0.1:47811, contract version {version}")]  # fmt: skip
    # The pulse is the room; the annotations are the names in it. A pulse up
    # with no annotator shows bare pets, so the doctor names the annotator too.
    problem = annotator_problem(ctx.state_dir / ANNOTATIONS_NAME, time.time())
    if problem:
        results.append(Result("pets", AMBER, problem,
                              fix="wait for retinue's spend tick, or run the doctor",
                              fix_safe=True))  # fmt: skip
    return results
