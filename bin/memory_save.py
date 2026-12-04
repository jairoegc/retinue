# ----------------------------------------------------------------------------
#  FILE     memory_save.py
#  PURPOSE  Save a delegated run's answer to its org's local memory store.
#  PART OF  retinue
#  CREATED  2026-12-03
# ----------------------------------------------------------------------------
#  WHY      agent-memory 3.2 / D5: a run's final text is saved as a
#           `discovery` summary, attributed to the agent and the task.
#  READ     `<state>/memory/<org>/` is the org's store (3.1 makes it); the
#           binary is the highest version under the opt folder.
#  GOTCHA   Never raises and never blocks a run: any failure returns False.
#           Nothing is saved for an org without a store folder, and nothing
#           that matches the secrets guard's token patterns.
# ----------------------------------------------------------------------------
"""Save a delegated run to the org's memory store."""

import logging
import os
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

MAX_CHARS = 4000
TIMEOUT_S = 20
DEFAULT_OPT = Path.home() / ".local/opt/engram"


def _binary(opt: Path) -> Path | None:
    found = sorted(Path(opt).glob("*/engram"))
    return found[-1] if found else None


def _secret_in(text: str) -> str | None:
    gate_dir = Path(__file__).resolve().parent.parent / "gate"
    if str(gate_dir) not in sys.path:
        sys.path.insert(0, str(gate_dir))
    from guard_secrets import TOKEN_PATTERNS

    for label, pattern in TOKEN_PATTERNS.items():
        if pattern.search(text):
            return label
    return None


def save_run(
    state: Path,
    opt: Path,
    org: str,
    agent: str,
    task: str | None,
    text: str,
) -> bool:
    """Save `text` as a discovery in `org`'s store; True when it was saved."""
    try:
        store = Path(state) / "memory" / org
        binary = _binary(opt)
        if not store.is_dir() or binary is None or not text.strip():
            return False
        if _secret_in(text):
            logger.warning("memory: run of %s not saved, it holds a secret", agent)
            return False
        title = f"{agent} run" + (f" ({task})" if task else "")
        body = text.strip()[:MAX_CHARS]
        env = {
            **os.environ,
            "ENGRAM_DATA_DIR": str(store),
            "ENGRAM_NO_UPDATE_CHECK": "1",
        }
        done = subprocess.run(
            [str(binary), "save", title, body, "--type", "discovery", "--project", org],
            check=False,
            env=env,
            capture_output=True,
            timeout=TIMEOUT_S,
        )
        return done.returncode == 0
    except Exception as exc:  # noqa: BLE001  a courtesy: never fail the run
        logger.warning("memory: save failed (%s)", exc)
        return False
