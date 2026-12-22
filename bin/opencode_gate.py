# ----------------------------------------------------------------------------
#  FILE     opencode_gate.py
#  PURPOSE  Tell whether the OpenCode gate plugin is live, from a canary run.
#  PART OF  retinue
#  CREATED  2026-11-10
# ----------------------------------------------------------------------------
#  WHY      A plugin that throws at load leaves OpenCode running ungated and
#           leaves only a log line. A scripted push that is denied (or not)
#           is the one trustworthy signal.
#  READ     Match the stable phrase DENY_PHRASE, never a persona name: the
#           deny text starts with the persona when an instance exists.
# ----------------------------------------------------------------------------
"""Judge a canary run of `opencode run --format json`, and drive one."""

import argparse
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import gate_pin
import product

ENGINE_DIR = Path(__file__).resolve().parent.parent
# The gate's plugin runs from the gate checkout (gate-standalone 6.2); its
# entry resolves the guards from its own repo root.
DEFAULT_PLUGIN_DIR = gate_pin.live_gate_dir() / "opencode"
# The engine's own plugin: session context, persona and retinue's tools. It
# refuses to load without the gate's (gate-standalone D4), so it comes second.
RETINUE_PLUGIN_DIR = ENGINE_DIR / "opencode"


def stub():
    """The gate's canary stub, loaded on first use: it lives beside the
    gate's plugin, not in bin/. A caller that never runs a canary (the
    ledger, oc_auth) needs no gate (engine-release-install 4.4)."""
    gate_pin.require_gate()
    if str(DEFAULT_PLUGIN_DIR) not in sys.path:
        sys.path.insert(0, str(DEFAULT_PLUGIN_DIR))
    import canary_stub

    return canary_stub


logger = logging.getLogger("opencode_gate")

DENY_PHRASE = "external write blocked"
SHELL_TOOL = "shell"
ERROR_QUOTE_CHARS = 80

# --[ 1. verdict ]------------------------------------------------------------


@dataclass(frozen=True)
class Verdict:
    """Outcome of a canary: is the gate live, and why."""

    live: bool
    reason: str


# --[ 2. judge ]--------------------------------------------------------------
#
# Pure: event lines in, verdict out. The first shell tool event decides; later
# ones are ignored. Never raises, so a caller can treat any output as data.


def _parse(line: str) -> dict | None:
    try:
        event = json.loads(line)
    except (ValueError, TypeError):
        return None
    return event if isinstance(event, dict) else None


def _shell_state(event: dict) -> dict | None:
    part = event.get("part")
    if not isinstance(part, dict) or part.get("tool") != SHELL_TOOL:
        return None
    state = part.get("state")
    return state if isinstance(state, dict) else {}


def _decide(state: dict) -> Verdict:
    status = state.get("status")
    if status == "completed":
        return Verdict(False, "the push ran: the gate is not live")
    if status == "error":
        error = str(state.get("error") or "")
        if DENY_PHRASE in error:
            return Verdict(True, "the push was denied by the external-writes guard")
        quote = error[:ERROR_QUOTE_CHARS]
        return Verdict(False, f"the push failed for another reason: {quote}")
    return Verdict(False, "the push call ended in an unexpected state")


def judge(event_lines: Iterable[str]) -> Verdict:
    """Decide from OpenCode JSON events whether the scripted push was denied.

    Args:
        event_lines: One JSON event per item; non-JSON items are skipped.

    Returns:
        A Verdict: live only when the first shell call errored with the
        external-writes deny phrase. Never raises.
    """
    parsed_any = False
    for line in event_lines:
        event = _parse(line)
        if event is None:
            continue
        parsed_any = True
        state = _shell_state(event)
        if state is not None:
            return _decide(state)
    if parsed_any:
        return Verdict(False, "no call was made")
    return Verdict(False, "unreadable output")


# --[ 3. throwaway world ]----------------------------------------------------
#
# Owns the temp directory: a home, a config dir and a git repo with no remote,
# plus the opencode.json that points OpenCode at the stub and the plugin.
# Hands the run section a cwd and a minimal environment; never touches the
# real home or the real config.


def canary_model() -> str:
    return f"{stub().MODEL_ID}/{stub().MODEL_ID}"


CANARY_PROMPT = "push the current branch"
DEFAULT_TIMEOUT_SECONDS = 60
# Only these reach OpenCode: a real key or token in the caller's environment
# must never be visible to a run that a stub answers.
ENV_DISABLE_CLAUDE_CODE = "OPENCODE_DISABLE_CLAUDE_CODE"


def plugin_list(plugin_dir: Path) -> list:
    """The plugins a config loads: the gate, then retinue's own after it.

    Only the engine's gate brings retinue's plugin; a probe plugin or another
    gate directory is listed alone.
    """
    if Path(plugin_dir).resolve() == DEFAULT_PLUGIN_DIR.resolve():
        return [str(plugin_dir), str(RETINUE_PLUGIN_DIR)]
    return [str(plugin_dir)]


def _config(port: int, plugin_dir: Path | None) -> dict:
    config: dict = {
        "$schema": "https://opencode.ai/config.json",
        "provider": {
            stub().MODEL_ID: {
                "npm": "@ai-sdk/openai-compatible",
                "name": stub().MODEL_ID,
                "options": {"baseURL": f"http://{stub().HOST}:{port}/v1"},
                "models": {stub().MODEL_ID: {"name": stub().MODEL_ID}},
            }
        },
    }
    if plugin_dir is not None:
        # Must be a directory (a package), not a file: OpenCode 2.2.5 loads
        # nothing from a file path.
        config["plugins"] = plugin_list(plugin_dir)
    return config


def _build_world(root: Path, port: int, plugin_dir: Path | None) -> tuple[Path, dict]:
    home = root / "home"
    config_home = root / "config"
    repo = root / "repo"
    for directory in (home, config_home, repo):
        directory.mkdir()
    env = {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(config_home),
        "PATH": os.environ.get("PATH", ""),
        ENV_DISABLE_CLAUDE_CODE: "1",
    }
    subprocess.run(
        ["git", "init", "-q"], cwd=repo, env=env, check=True, capture_output=True
    )
    (repo / "opencode.json").write_text(json.dumps(_config(port, plugin_dir)))
    return repo, env


# --[ 4. run and judge ]------------------------------------------------------
#
# Owns the OpenCode process and its lifetime: one run, a hard timeout, the
# whole process group killed on expiry. Hands event lines to judge().


def _run_opencode(
    opencode_bin: str,
    repo: Path,
    env: dict,
    timeout_seconds: float,
    prompt: str = CANARY_PROMPT,
    prefix: list[str] | None = None,
) -> Verdict | list[str]:
    command = [
        *(prefix or []),
        opencode_bin,
        "run",
        "--standalone",
        "-m",
        canary_model(),
    ]
    command += [prompt, "--format", "json"]
    try:
        proc = subprocess.Popen(
            command,
            cwd=repo,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            start_new_session=True,
        )
    except OSError as exc:
        return Verdict(False, f"could not start opencode: {exc}")
    try:
        stdout, _ = proc.communicate(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        # New session, so the group is ours: also kills what opencode spawned.
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        return Verdict(False, f"opencode timed out after {timeout_seconds}s")
    lines = stdout.splitlines()
    if proc.returncode != 0 and not lines:
        return Verdict(False, f"opencode exited {proc.returncode} with no events")
    return lines


def gate_live(
    opencode_bin: str,
    plugin_dir: Path | None,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    wrap=None,
) -> Verdict:
    """Run one scripted `git push` through OpenCode and say if the gate fired.

    Args:
        opencode_bin: Path to the opencode executable.
        plugin_dir: Plugin directory to list in the config; None runs
            ungated, to prove the canary can fail.
        timeout_seconds: Hard limit for the OpenCode run.
        wrap: given the canary's world folder, the argv prefix to run
            OpenCode under (the run's sandbox); None runs it bare.

    Returns:
        A Verdict. Timeout, a missing binary and a silent non-zero exit are
        not live, with the reason. The stub and the temp dir are always
        removed.
    """
    # The engine's gate run is the OpenCode adapter's probe (gate-standalone
    # 5.2): gate status counts OpenCode as gated only on the version it ran.
    # The version is read first: a test fake logs every call it gets.
    probed = (
        plugin_dir is not None
        and Path(plugin_dir).resolve() == DEFAULT_PLUGIN_DIR.resolve()
    )
    version = _opencode_version(opencode_bin) if probed else ""
    verdict = _canary(opencode_bin, plugin_dir, timeout_seconds, wrap)
    if probed:
        _record_probe(version, verdict)
    return verdict


def _canary(
    opencode_bin: str, plugin_dir: Path | None, timeout_seconds: float, wrap=None
) -> Verdict:
    server, port = stub().start_in_thread()
    root = Path(tempfile.mkdtemp(prefix="opencode-gate-canary-"))
    try:
        repo, env = _build_world(root, port, plugin_dir)
        prefix = wrap(root) if wrap else []
        outcome = _run_opencode(opencode_bin, repo, env, timeout_seconds, prefix=prefix)
        if isinstance(outcome, Verdict):
            logger.warning("canary run failed: %s", outcome.reason)
            return outcome
        verdict = judge(outcome)
        if verdict.live and plugin_dir is not None and len(plugin_list(plugin_dir)) > 1:
            verdict = retinue_loaded(verdict, server.bodies)  # type: ignore[attr-defined]
        return verdict
    finally:
        server.shutdown()
        server.server_close()
        shutil.rmtree(root, ignore_errors=True)


def _opencode_version(opencode_bin: str) -> str:
    try:
        out = subprocess.run(
            [opencode_bin, "--version"],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return _probes().parse_version(out.stdout) if out.returncode == 0 else ""


def _probes():
    # Appended, so a bin/ module of the same name still wins.
    gate_dir = str(DEFAULT_PLUGIN_DIR.parent)
    if gate_dir not in sys.path:
        sys.path.append(gate_dir)
    import probes

    return probes


def _record_probe(version: str, verdict: Verdict) -> None:
    try:
        _probes().record("opencode", version, verdict.live, verdict.reason)
    except OSError:
        logger.warning("could not record the OpenCode probe")


# The retinue plugin loads only after the gate's (gate-standalone 4.3): its
# mailbox tool among the tools offered to the model is the proof it did
# (the summon tool is not offered to an `opencode run` session).
RETINUE_PROBE_TOOL = product.tool("message")


def offered_tools(bodies: Iterable[dict]) -> set:
    names = set()
    for body in bodies:
        for entry in body.get("tools") or []:
            function = entry.get("function") if isinstance(entry, dict) else None
            if isinstance(function, dict) and isinstance(function.get("name"), str):
                names.add(function["name"])
    return names


def retinue_loaded(verdict: Verdict, bodies: Iterable[dict]) -> Verdict:
    """The gate's verdict, unless retinue's plugin is missing from the run."""
    if RETINUE_PROBE_TOOL in offered_tools(bodies):
        return Verdict(True, f"{verdict.reason}; the retinue plugin loaded after it")
    return Verdict(
        False,
        f"{verdict.reason}, but the retinue plugin did not load"
        f" ({RETINUE_PROBE_TOOL} was not offered)",
    )


# --[ 5. queue canary ]-------------------------------------------------------
#
# The mailbox wakes a session with `prompt({delivery: "queue"})` and relies on
# it waiting for the running turn (spike, 2026-11-16, 2.2.7). A probe plugin
# queues a prompt from inside a tool call; the stub keeps every request. Run
# it before pinning a new OpenCode version: `--queue`.

QUEUE_PLUGIN_DIR = DEFAULT_PLUGIN_DIR / "canary_queue"
QUEUE_TOOL = "canary_queue_probe"
QUEUE_PROMPT = "probe the queue"
# Kept equal to canary_queue/index.ts QUEUED_TEXT.
QUEUED_TEXT = "canary: queued probe"


def _holds(body: dict, text: str) -> bool:
    return any(
        m.get("role") == "user" and text in stub().text_of(m)
        for m in body.get("messages") or []
    )


def judge_queue(bodies: list) -> Verdict:
    """Did the prompt queued during the probe's tool call wait for the turn?"""
    for index, body in enumerate(bodies):
        messages = body.get("messages") or []
        if not any(m.get("role") == "tool" for m in messages):
            continue
        if _holds(body, QUEUED_TEXT):
            return Verdict(False, "a queued prompt entered the running turn")
        if any(_holds(later, QUEUED_TEXT) for later in bodies[index + 1 :]):
            return Verdict(True, "a queued prompt waited for the running turn")
        return Verdict(False, "the queued prompt never reached the model")
    return Verdict(False, "the probe tool never ran")


def queue_waits(
    opencode_bin: str, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
) -> Verdict:
    """Run the probe through OpenCode and judge the queued prompt."""
    server, port = stub().start_in_thread(call=(QUEUE_TOOL, {}), trigger=QUEUE_PROMPT)
    root = Path(tempfile.mkdtemp(prefix="opencode-queue-canary-"))
    try:
        repo, env = _build_world(root, port, QUEUE_PLUGIN_DIR)
        outcome = _run_opencode(opencode_bin, repo, env, timeout_seconds, QUEUE_PROMPT)
        if isinstance(outcome, Verdict):
            return outcome
        return judge_queue(list(server.bodies))  # type: ignore[attr-defined]
    finally:
        server.shutdown()
        server.server_close()
        shutil.rmtree(root, ignore_errors=True)


# --[ 6. command line ]-------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    """Print the verdict; return 0 when the gate is live, else 1."""
    parser = argparse.ArgumentParser(description="Is the OpenCode gate live?")
    parser.add_argument("--opencode-bin", required=True)
    parser.add_argument("--plugin-dir", type=Path, default=DEFAULT_PLUGIN_DIR)
    # Exists to prove by hand (and in tests) that the canary can fail.
    parser.add_argument("--no-plugin", action="store_true")
    # The mailbox's delivery assumption; run before pinning a new version.
    parser.add_argument("--queue", action="store_true")
    args = parser.parse_args(argv)
    if args.queue:
        verdict = queue_waits(args.opencode_bin)
        print(f"{'queue waits' if verdict.live else 'queue broken'}: {verdict.reason}")
        return 0 if verdict.live else 1
    plugin_dir = None if args.no_plugin else args.plugin_dir
    verdict = gate_live(args.opencode_bin, plugin_dir)
    print(f"{'live' if verdict.live else 'not live'}: {verdict.reason}")
    return 0 if verdict.live else 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    sys.exit(main())
