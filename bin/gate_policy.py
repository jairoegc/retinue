# ----------------------------------------------------------------------------
#  FILE     gate_policy.py
#  PURPOSE  Write the gate's policy file from the retinue instance.
#  PART OF  retinue
#  CREATED  2026-11-29
# ----------------------------------------------------------------------------
#  WHY      The gate reads one declarative JSON and no retinue code
#           (gate-standalone D2). Everything it needs to know about this
#           instance (agents by folder, grants, state owners, gated scripts,
#           scoped CLIs, names, protected paths) is written here.
#  READ     The policy lists its source files with their sha256: the gate
#           refuses a policy whose sources changed, so a roster or grants
#           edit without a fresh policy fails closed. Only grants.py and
#           recruit.py call refresh(); any other roster edit needs
#           `gate_policy.py write` (doctor reports a stale policy).
#  GOTCHA   Atomic write (temp file + rename): a guard never reads half a
#           policy. The file is the operator's: mode 0600.
# ----------------------------------------------------------------------------
"""Generate the gate policy.

Usage:
    python3 bin/gate_policy.py write    # (re)write the policy file
    python3 bin/gate_policy.py check    # exit 1 when the file differs
    python3 bin/gate_policy.py show     # print what would be written
"""

import json
import os
import sys
import tempfile
from pathlib import Path

import agent_manifest
import grants
import instance
import product
import state_paths

ENGINE_HOME = Path(__file__).resolve().parent.parent

import gate_pin


# The engine carries no gate (engine-release-install 4.4): the policy is
# written by the gate's own module, from the gate that runs. Loaded on first
# use, so a caller after a constant here (the ledger) needs no gate.
def _policy():
    gate_pin.require_gate()
    import policy

    return policy


def __getattr__(name: str):
    if name == "policy":  # gate_policy.policy, as callers reach it
        return _policy()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# Engine scripts whose subcommands change something only the operator may
# change. A subcommand not listed as free is gated: new ones start gated.
GATED_SCRIPTS = {
    "bin/grant.py": ["list"],
    # Everything local; `file` creates a GitHub issue and stays gated.
    "bin/learn.py": [
        "classify", "commit", "review", "merge", "drop", "install", "draft",
    ],
    # Sends go only to operator-set destinations (self-notify D2, D6); the
    # script refuses any destination argument. New subcommands start gated.
    "bin/notify.py": ["send", "test", "status", "channels"],
}  # fmt: skip

# Front-end data folders, home-relative: they hold the server password and
# the owner login, so no session reads them. A new front-end adds a line.
FRONT_END_STORES = {"T3 Code's data folder": ".t3"}
# Front-end host CLIs run with the owner login and every scope. Retinue
# starts threads from its own scripts; no tool call runs these.
REFUSED_PROGRAMS = {"t3": "T3 Code's CLI"}
# Where the OpenCode server keeps one folder per account (logins, sessions);
# headless_opencode.DEFAULT_ACCOUNTS_ROOT, kept equal by a test.
OPENCODE_ACCOUNTS_DIR = product.data_dir() / "opencode"
# The agent mailbox (mailbox.MAILBOX_FILE; a test keeps them equal).
MAILBOX_FILE = product.state_dir() / "mailbox.sqlite3"
REGENERATE = f"python3 {ENGINE_HOME / 'bin' / 'gate_policy.py'} write"


def regenerate(home: Path) -> str:
    """The command that rewrites the policy, through `current` when the
    engine is adopted (D7). It goes into the policy, so it must not depend
    on which copy of the engine wrote it, or the doctor calls a policy
    written from the checkout stale when it runs from the install."""
    return f"python3 {instance.engine_dir(home) / 'bin' / 'gate_policy.py'} write"


def accounts_pattern() -> str:
    # `${XDG_DATA_HOME:-$HOME/.local/share}/retinue/...` closes a brace inside
    # the tail, so a `}` may sit before the last two components.
    import re

    tail = OPENCODE_ACCOUNTS_DIR.relative_to(Path.home()).as_posix()
    head, rest = tail.rsplit("/", 2)[0], "/".join(tail.rsplit("/", 2)[1:])
    return re.escape(head) + r"\}?/" + re.escape(rest)


def protected() -> list:
    import re

    return [
        {
            # Per-account OpenCode logins and state live under this root.
            "label": "the OpenCode account folders",
            "pattern": accounts_pattern(),
            "hint": (
                " Ask the orchestrator for what you need; account logins are not"
                " readable from a session."
            ),
        },
        {
            # The store and its -wal / -shm companions: only the mailbox reads it.
            "label": "the agent mailbox",
            "pattern": re.escape(MAILBOX_FILE.name),
            "hint": (
                f" Read and post with the {product.tool('inbox')} and"
                f" {product.tool('message')} tools."
            ),
        },
    ]


def _jsonable_table(table: list) -> list:
    out = []
    for folder, gated in table:
        if isinstance(gated, str):
            out.append({"folder": str(folder), "unreadable": gated})
        else:
            scripts = {path: sorted(free) for path, free in gated.items()}
            out.append({"folder": str(folder), "scripts": scripts})
    return out


def mailbox_script(home: Path) -> Path:
    """Through `current` when the engine is adopted (D7): the gate resolves
    it at each check, so an adoption needs no new policy."""
    return instance.engine_dir(home) / "bin" / "mailbox.py"


def sources(home: Path) -> dict:
    """Every file the policy is built from, with its sha256 ("" if absent).

    Taken before anything is read: a file that changes during generation
    leaves the policy stale, so the gate fails closed instead of trusting
    content older than its hash.
    """
    try:
        roster = json.loads((home / "roster.json").read_text())
    except (OSError, ValueError):
        roster = {}
    if not isinstance(roster, dict):
        roster = {}
    files = [home / "instance.json", home / "roster.json", home / grants.GRANTS_FILE]
    # The state migration's marker moves the state folder: flipping it leaves
    # the policy stale until it is written again (bin/migrate_state.py does).
    files.append(state_paths.marker_path())
    for agent in (roster.get("agents") or {}).values():
        if isinstance(agent, dict) and agent.get("home"):
            files.append(Path(agent["home"]).expanduser() / agent_manifest.FILENAME)
    seen = {}
    for path in files:
        key = str(path)
        if key not in seen:
            seen[key] = _policy().file_digest(path)
    return seen


def generate(home: Path) -> dict:
    """The policy for the instance at `home`.

    Raises:
        instance.InstanceError: the instance can't be read.
        grants.GrantError: grants.json can't be read.
    """
    home = Path(home).resolve()
    digests = sources(home)
    # Uncached: a refresh right after a roster or grants edit in the same
    # process must see the edit, not the instance loaded before it.
    loaded = instance.Instance(home, lenient=True)
    roster = loaded.roster
    gate = loaded.service("gate")
    gate_agent = roster["agents"].get(gate["agent"], {})
    table = agent_manifest.gate_table(home / "roster.json")
    agents = {}
    for agent_id, agent in roster["agents"].items():
        if not agent.get("home"):
            continue
        entry = {"folder": str(Path(agent["home"]).expanduser())}
        if agent.get("org"):
            entry["org"] = agent["org"]
        if isinstance(agent.get("trusted_mcp"), dict):
            entry["trusted_mcp"] = agent["trusted_mcp"]
        agents[agent_id] = entry
    data = {
        "version": _policy().VERSION,
        "generated_by": "retinue",
        "regenerate": regenerate(home),
        "sources": digests,
        "names": {
            "gate": gate_agent.get("persona", "Gate"),
            "orchestrator": loaded.orchestrator["display"],
            "tools": {name: product.tool(name) for name in product.TOOLS},
        },
        "delegated_env": gate["delegated_env"],
        "routine_env": grants.ROUTINE_ENV,
        "orchestrator": loaded.orchestrator["id"],
        "repo_root": str(loaded.repo_root()),
        "orgs": sorted(loaded.data.get("orgs", {})),
        "agents": agents,
        "local_mcp": loaded.local_mcp(),
        "grants": {
            "file": str(home / grants.GRANTS_FILE),
            "via": "bin/grant.py",
            "records": grants.load_grants(home),
        },
        "state": {
            "folder": str(state_paths.state_root(home)),
            "owners": dict(roster.get("state_files", {})),
        },
        "scripts": GATED_SCRIPTS,
        "script_folders": _jsonable_table(table),
        "scoped_clis": loaded.scoped_clis(),
        "protected": protected(),
        "front_end_stores": FRONT_END_STORES,
        "refused_programs": REFUSED_PROGRAMS,
        "addons": {"twg": {}, "mailbox": {"script": str(mailbox_script(home))}},
        "approval_cards": loaded.data["services"]["gate"].get("approval_cards") is True,
        "session_check": product.NAME,
    }
    return _policy().validate(data)


def render(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def write(home: Path, path: Path | None = None) -> Path:
    """Write the policy atomically; returns its path."""
    path = path or _policy().policy_path()
    text = render(generate(home))
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".gate-", suffix=".json")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return path


def current(home: Path, path: Path | None = None) -> bool:
    """True when the file on disk equals a fresh generation."""
    path = path or _policy().policy_path()
    try:
        return path.read_text() == render(generate(home))
    except FileNotFoundError:
        return False


def refresh(home: Path | None = None) -> bool:
    """Rewrite the policy when it is missing or stale; never raises.

    Returns True when the file is current afterwards.
    """
    try:
        home = home or instance.resolve_pointer(instance.POINTER)
        if current(home):
            return True
        write(home)
        return True
    except Exception as exc:  # noqa: BLE001 - the gate fails closed on its own
        print(f"gate_policy: not refreshed, {exc}", file=sys.stderr)
        return False


def main(argv: list) -> int:
    command = argv[1] if len(argv) > 1 else "write"
    home = instance.resolve_pointer(instance.POINTER)
    if command == "write":
        print(write(home))
        return 0
    if command == "check":
        fresh = current(home)
        print("current" if fresh else f"stale: run {regenerate(home)}")
        return 0 if fresh else 1
    if command == "show":
        sys.stdout.write(render(generate(home)))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
