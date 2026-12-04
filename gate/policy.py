# ----------------------------------------------------------------------------
#  FILE     policy.py
#  PURPOSE  The gate's policy file: load, validate, and answer the guards.
#  PART OF  retinue
#  CREATED  2026-11-29
# ----------------------------------------------------------------------------
#  WHY      The guards read one declarative JSON and nothing of retinue
#           (gate-standalone D2). Retinue writes it with bin/gate_policy.py;
#           anyone may write one by hand.
#  READ     Missing policy: load() returns None and each guard falls back to
#           its fail-closed rule. A policy that doesn't parse, holds an
#           unknown key, or whose source files changed since it was written
#           raises PolicyError: run_guard turns that into a deny.
#  GOTCHA   Hooks run on system python3 (3.10): stdlib only.
#  GOTCHA   `agents` keeps the roster's order: agent_for_dir takes the first
#           home that holds a folder, as the roster lookup always did.
# ----------------------------------------------------------------------------

import hashlib
import json
import os
from pathlib import Path

POLICY_ENV = "RETINUE_GATE_POLICY"
VERSION = 1

# Every key the gate knows. One it doesn't is refused by name: a policy
# written for a newer gate must not be half-read.
KEYS = {
    "version": int,
    "generated_by": str,
    "regenerate": str,
    "sources": dict,
    "names": dict,
    "delegated_env": str,
    "routine_env": str,
    "orchestrator": str,
    "repo_root": str,
    "orgs": list,
    "agents": dict,
    # Servers whose writes stay on this machine, named by the operator.
    "local_mcp": dict,
    "grants": dict,
    "state": dict,
    "scripts": dict,
    "script_folders": list,
    "scoped_clis": dict,
    "protected": list,
    "front_end_stores": dict,
    "refused_programs": dict,
    "addons": dict,
    "approval_cards": bool,
    # The OpenCode plugin whose per-session check must answer (handle.ts).
    "session_check": str,
}
AGENT_KEYS = {"folder", "org", "trusted_mcp"}
NAME_KEYS = {"gate", "orchestrator", "tools"}
GRANT_KEYS = {"file", "via", "records"}
STATE_KEYS = {"folder", "owners"}
PROTECTED_KEYS = {"label", "pattern", "hint"}
FOLDER_KEYS = {"folder", "scripts", "unreadable"}
ADDONS = {"twg", "mailbox"}


class PolicyError(Exception):
    """The policy exists but can't be used; the text says why.

    `stale` holds the policy itself when it parsed and only its sources
    changed: a guard may still use it to tell where things are (the state
    folder, an agent's own folder), never to allow what it vouches for.
    """

    def __init__(self, message: str, stale: "Policy | None" = None) -> None:
        super().__init__(message)
        self.stale = stale


def default_policy_path() -> Path:
    return Path.home() / ".config" / "retinue-gate" / "gate.json"


def policy_path() -> Path:
    override = os.environ.get(POLICY_ENV)
    if override:
        return Path(override).expanduser()
    return default_policy_path()


def file_digest(path: Path) -> str:
    """sha256 of a file's bytes, or "" when it doesn't exist."""
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except FileNotFoundError:
        return ""
    except OSError as exc:
        raise PolicyError(f"cannot read {path}: {exc}") from exc


def _unknown(where: str, data: dict, known: set) -> None:
    extra = sorted(set(data) - known)
    if extra:
        raise PolicyError(f"unknown key {extra[0]!r} in {where}")


def validate(data) -> dict:
    """The policy, checked; raises PolicyError naming the first problem."""
    if not isinstance(data, dict):
        raise PolicyError("the policy is not a JSON object")
    _unknown("the policy", data, set(KEYS))
    for key, kind in KEYS.items():
        if key in data and not isinstance(data[key], kind):
            raise PolicyError(f"{key!r} must be {kind.__name__}")
    if data.get("version") != VERSION:
        raise PolicyError(f"version {data.get('version')!r} is not {VERSION}")
    _unknown("names", data.get("names", {}), NAME_KEYS)
    _unknown("grants", data.get("grants", {}), GRANT_KEYS)
    _unknown("state", data.get("state", {}), STATE_KEYS)
    _unknown("addons", data.get("addons", {}), ADDONS)
    for agent_id, agent in data.get("agents", {}).items():
        if not isinstance(agent, dict) or not isinstance(agent.get("folder"), str):
            raise PolicyError(f"agent {agent_id!r} needs a folder")
        _unknown(f"agent {agent_id!r}", agent, AGENT_KEYS)
    for entry in data.get("protected", []):
        if not isinstance(entry, dict) or not {"label", "pattern"} <= set(entry):
            raise PolicyError("a protected entry needs a label and a pattern")
        _unknown("a protected entry", entry, PROTECTED_KEYS)
    for entry in data.get("script_folders", []):
        if not isinstance(entry, dict) or "folder" not in entry:
            raise PolicyError("a script folder needs a folder")
        _unknown("a script folder", entry, FOLDER_KEYS)
    return data


def stale_source(data: dict) -> str | None:
    """The first source file that changed since the policy was written."""
    for path, digest in data.get("sources", {}).items():
        if file_digest(Path(path)) != digest:
            return path
    return None


def load(path: Path | None = None) -> "Policy | None":
    """The policy, None when there is no file, PolicyError when unusable."""
    path = path or policy_path()
    try:
        text = path.read_text()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise PolicyError(f"cannot read {path}: {exc}") from exc
    try:
        data = validate(json.loads(text))
    except ValueError as exc:
        raise PolicyError(f"{path} does not parse: {exc}") from exc
    changed = stale_source(data)
    if changed is not None:
        hint = data.get("regenerate")
        again = f" Regenerate it: {hint}" if hint else ""
        raise PolicyError(
            f"{changed} changed after the policy was written.{again}",
            stale=Policy(data),
        )
    return Policy(data)


def canonical(path) -> Path:
    return Path(path).expanduser().resolve()


def main_repo(path: Path) -> Path:
    """The main checkout of a linked worktree, or `path` itself."""
    # A linked worktree's .git is a file: `gitdir: <main>/.git/worktrees/<n>`.
    git = Path(path) / ".git"
    if not git.is_file():
        return Path(path)
    gitdir = Path(git.read_text().removeprefix("gitdir:").strip())
    if gitdir.parent.name != "worktrees":
        return Path(path)
    return gitdir.parent.parent.parent.resolve()


def covers(root: Path, target: Path) -> bool:
    # is_relative_to on resolved paths: `Purchases-old` is not under `Purchases`.
    return target == root or target.is_relative_to(root)


class Policy:
    """Read-only answers from one validated policy."""

    def __init__(self, data: dict) -> None:
        self.data = data
        self.names = data.get("names", {})
        self.agents = data.get("agents", {})
        self.orchestrator = data.get("orchestrator")

    # ---- names ----

    def tool(self, name: str) -> str:
        return self.names.get("tools", {}).get(name, name)

    # ---- agents and folders ----

    def agent_for_dir(self, project_dir: Path) -> str | None:
        """The first agent whose folder holds project_dir, in policy order."""
        project_dir = canonical(project_dir)
        for agent_id, agent in self.agents.items():
            home = canonical(agent["folder"])
            if project_dir == home or home in project_dir.parents:
                return agent_id
        return None

    def agent_folder(self, agent_id: str) -> Path:
        return canonical(self.agents[agent_id]["folder"])

    def trusted_mcp(self, agent_id: str) -> dict:
        trusted = self.agents.get(agent_id, {}).get("trusted_mcp")
        return trusted if isinstance(trusted, dict) else {}

    def local_mcp(self) -> dict:
        """{server: gated words} for the operator's local MCP servers.

        A malformed entry is left out, never half-read: the server then
        keeps the draft path.
        """
        found = {}
        for name, entry in (self.data.get("local_mcp") or {}).items():
            if not isinstance(entry, dict) or entry.get("by") != "operator":
                continue
            gated = entry.get("gated", [])
            if not isinstance(gated, list) or not all(
                isinstance(w, str) for w in gated
            ):
                continue
            found[name] = {w.lower() for w in gated}
        return found

    def orgs(self) -> list:
        known = set(self.data.get("orgs", []))
        known.update(a["org"] for a in self.agents.values() if a.get("org"))
        return sorted(known)

    def session_org(self, folder: Path) -> str | None:
        """The org of the agent a folder belongs to: a roster agent's folder
        (innermost first), a repo under an org folder (worktrees follow their
        main checkout), or the org folder itself."""
        path = canonical(folder)
        root = canonical(self.data.get("repo_root", "~/repo"))
        orgs = self.orgs()
        homes = sorted(
            ((canonical(a["folder"]), a.get("org")) for a in self.agents.values()),
            key=lambda item: len(item[0].parts),
            reverse=True,
        )

        def home_org(p: Path):
            for home, org in homes:
                if p == home or home in p.parents:
                    return True, org
            return False, None

        found, org = home_org(path)
        if found and org:
            return org
        if not found:
            located = self._repo_of(path, root, orgs)
            if located is not None:
                repo_org, repo = located
                inner, org = home_org(repo)
                org = org if inner else repo_org
                if org:
                    return org
        try:
            parts = path.relative_to(root).parts
        except ValueError:
            return None
        return parts[0] if parts and parts[0] in orgs else None

    @staticmethod
    def _repo_of(path: Path, root: Path, orgs: list):
        try:
            parts = path.relative_to(root).parts
        except ValueError:
            return None
        if len(parts) < 2 or parts[0] not in orgs:
            return None
        top = root / parts[0] / parts[1]
        if not top.is_dir():
            return None
        repo = canonical(main_repo(top))
        if repo.parent != root / parts[0]:
            repo = top
        if repo.name.startswith("."):
            return None
        return parts[0], repo

    # ---- grants ----

    def grants_file(self) -> Path | None:
        name = self.data.get("grants", {}).get("file")
        return canonical(name) if name else None

    def grant_records(self) -> list:
        return list(self.data.get("grants", {}).get("records", []))

    def write_denial(
        self, agent_id: str, target: Path, routine: str | None, grants: bool = True
    ) -> str | None:
        """Why `agent_id` may not write `target`, or None when it may.

        With grants=False only the agent's own folder is open.
        """
        if agent_id == self.orchestrator:
            return None
        resolved = canonical(target)
        if covers(self.agent_folder(agent_id), resolved):
            return None
        for record in self.grant_records() if grants else []:
            if record.get("agent") != agent_id:
                continue
            if record.get("routine") and record["routine"] != routine:
                continue
            if covers(canonical(record["path"]), resolved):
                return None
        return f"{resolved} is outside {agent_id}'s home and no grant covers it."

    # ---- state files ----

    def state_folder(self) -> Path | None:
        folder = self.data.get("state", {}).get("folder")
        return canonical(folder) if folder else None

    def state_owners(self) -> dict:
        return dict(self.data.get("state", {}).get("owners", {}))

    # ---- scripts and CLIs ----

    def scripts(self) -> dict:
        """{path suffix: set of free subcommands}: matched by suffix."""
        return {k: set(v) for k, v in self.data.get("scripts", {}).items()}

    def script_table(self) -> list:
        """[(folder, {inner path: set(free)} | reason)] for folder-bound scripts."""
        table = []
        for entry in self.data.get("script_folders", []):
            folder = Path(entry["folder"])
            if "unreadable" in entry:
                table.append((folder, entry["unreadable"]))
            else:
                scripts = entry.get("scripts", {})
                table.append((folder, {k: set(v) for k, v in scripts.items()}))
        return table

    def scoped_clis(self) -> dict:
        return dict(self.data.get("scoped_clis", {}))

    def addon(self, name: str) -> dict | None:
        found = self.data.get("addons", {}).get(name)
        return found if isinstance(found, dict) else None
