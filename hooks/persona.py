# ----------------------------------------------------------------------------
#  FILE     persona.py
#  PURPOSE  SessionStart hook: give an agent's session its persona card.
#  PART OF  retinue
# ----------------------------------------------------------------------------
#  WHY      The one delivery path that reaches every session kind:
#           interactive, `claude -p`, delegations and Remote Control (which
#           takes no --append-system-prompt). Nothing is written into the
#           agent's repo, so company repos get a persona too.
#  READ     Casts spec. The card comes from the instance's cast; the
#           dialogue rules from roles/dialogue.md.
#  GOTCHA   Fail-quiet, the opposite of the PreToolUse guards: a persona is
#           never worth a failed session. Errors go to stderr as one line;
#           doctor's cast area is where a broken cast shows up.
# ----------------------------------------------------------------------------

import json
import os
import sys
from pathlib import Path

from retinue_hooks import ENGINE_HOME, instance, load_instance

DIALOGUE_RULES = ENGINE_HOME / "roles/dialogue.md"


def agent_at(loaded: instance.Instance, cwd: Path) -> str | None:
    # Longest home wins: an agent's repo may sit inside another's.
    best, best_depth = None, -1
    for agent_id, agent in loaded.roster["agents"].items():
        # No home must not mean "here": Path("") resolves to the cwd.
        if not agent.get("home"):
            continue
        home = Path(agent["home"]).expanduser().resolve()
        inside = cwd == home or home in cwd.parents
        if inside and len(home.parts) > best_depth:
            best, best_depth = agent_id, len(home.parts)
    return best


def persona_context(event: dict) -> str | None:
    # Late import: bin/ is on sys.path only once retinue_hooks has loaded.
    import cast

    loaded = load_instance()
    if loaded is None:
        return None
    cwd = Path(event.get("cwd") or os.getcwd()).resolve()
    agent_id = agent_at(loaded, cwd)
    if agent_id is None:
        return None
    card = cast.persona_for(loaded, agent_id)
    if card is None:
        return None
    return f"{card}\n\n{DIALOGUE_RULES.read_text().strip()}"


def main() -> None:
    try:
        text = persona_context(json.load(sys.stdin))
    # Broad on purpose: any failure means "start without a persona".
    except Exception as exc:  # noqa: BLE001
        print(f"persona: skipped, {exc}", file=sys.stderr)
        return
    if text is None:
        return
    output = {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": text,
        }
    }
    json.dump(output, sys.stdout)


if __name__ == "__main__":
    main()
