# ----------------------------------------------------------------------------
#  FILE     retinue_hooks.py
#  PURPOSE  The engine side of the persona and session-context hooks.
#  PART OF  retinue
#  CREATED  2026-11-29
# ----------------------------------------------------------------------------
#  WHY      persona.py and session_context.py are retinue's, not the gate's:
#           they read the instance, so they live in the engine (gate-standalone
#           3.3). No guard imports this module.
#  GOTCHA   Agents may reach these files through a symlinked folder, or
#           through the forwarders left in gate/ until 6.2; ENGINE_HOME
#           resolves the link, so bin/ is always found.
# ----------------------------------------------------------------------------

import sys
from pathlib import Path

ENGINE_HOME = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE_HOME / "bin"))

import instance


def load_instance() -> "instance.Instance | None":
    """The operator's instance, or None when there is no pointer at all.

    Raises:
        instance.InstanceError: the pointer resolves but the instance can't
            be read.
    """
    try:
        home = instance.resolve_pointer(instance.POINTER)
    except instance.InstanceError:
        return None
    return instance.load(home, lenient=True)
