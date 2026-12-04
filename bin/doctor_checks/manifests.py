# ----------------------------------------------------------------------------
#  FILE     manifests.py
#  PURPOSE  Doctor area `manifests`: each recruited agent repo's agent.json.
#  PART OF  retinue
#  CREATED  2026-11-28
# ----------------------------------------------------------------------------
#  WHY      Freeze at recruit: the roster holds a copy of a manifest's role,
#           defaults and gated scripts, so an edit to agent.json changes
#           nothing until the operator recruits again. This area says when
#           the two drifted, when the repo breaks the standalone contract,
#           and when a CLI or MCP server it requires is missing. A repo
#           that owns `data/` keeps its private data there (dissolve-packs
#           D3): the folder must exist and be git-ignored.
#  READ     Reads files from the raw roster, so a broken manifest that the
#           lenient loader left out still shows here; asks git only whether
#           `data/` is ignored.
# ----------------------------------------------------------------------------
"""Doctor checks for agent repos that carry an `agent.json`."""

import json
import shutil
import subprocess
from pathlib import Path

import agent_manifest
import instance

from .core import AMBER, GREEN, RED, Context, Result

AREA = "manifests"
# What a standalone repo must not name (agent-manifest spec): the engine,
# the instance pointer, the instance's own files.
BREACHES = (
    ".config/retinue",
    "agents/retinue/",
    "retinue/bin",
    "roster.json",
    "instance.json",
)
SCAN_SUFFIXES = {".md", ".py", ".sh", ".ts", ".js", ".json", ".toml", ".yaml", ".yml"}
SCAN_MAX_BYTES = 512 * 1024
SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", ".pytest_cache"}
MAX_BREACHES = 5
# The owned folder that holds the operator's private data (dissolve-packs D3).
PRIVATE_DATA = "data"
EXAMPLE_DATA = "example"


def check_manifests(ctx: Context) -> list:
    """One line per recruited agent repo with a manifest, plus its problems."""
    if ctx.home is None:
        return []
    try:
        agents = json.loads((ctx.home / "roster.json").read_text())["agents"]
    except Exception as exc:  # noqa: BLE001 - the instance area reports it
        return [Result(AREA, AMBER, f"roster unreadable: {exc}")]
    results = []
    for agent_id, entry in sorted(agents.items()):
        home = entry.get("home") if isinstance(entry, dict) else None
        if not home:
            continue
        repo = Path(home).expanduser()
        if not (repo / agent_manifest.FILENAME).is_file():
            continue
        results.extend(check_one(agent_id, entry, repo))
    if not results:
        return [Result(AREA, GREEN, "no recruited agent repo has a manifest")]
    return results


def check_one(agent_id: str, entry: dict, repo: Path) -> list:
    try:
        manifest = agent_manifest.load(repo)
    except agent_manifest.ManifestError as exc:
        return [Result(
            AREA, RED,
            f"{agent_id}: {exc}; the gate falls back to the roster's copy of "
            "its gated scripts, or gates every script in it",
            fix=f"fix {repo / agent_manifest.FILENAME}",
        )]  # fmt: skip
    results = []
    wanted = manifest.role or manifest.name
    drift = instance.manifest_drift(manifest, entry)
    if entry.get("role") != wanted:
        drift.insert(0, ("role", wanted, entry.get("role")))
    frozen = {
        path: sorted(free) for path, free in sorted(manifest.gated_scripts.items())
    }
    if frozen != {k: sorted(v) for k, v in (entry.get("gated_scripts") or {}).items()}:
        drift.append(("gated_scripts", frozen, entry.get("gated_scripts")))
    if drift:
        keys = ", ".join(key for key, _, _ in drift)
        results.append(Result(
            AREA, AMBER, f"{agent_id}: agent.json differs from the roster in {keys}",
            fix=f"review the change, then python3 bin/recruit.py {repo}",
        ))  # fmt: skip
    for cli in manifest.requires.get("clis", ()):
        if shutil.which(cli) is None:
            results.append(Result(
                AREA, AMBER, f"{agent_id} requires {cli}, not on the PATH",
                fix=f"install {cli}",
            ))  # fmt: skip
    configured = mcp_servers(repo)
    for server in manifest.requires.get("mcp", ()):
        if server not in configured:
            results.append(Result(
                AREA, AMBER, f"{agent_id} requires MCP server {server}, not configured",
                fix=f"add {server} to the repo's or its org's MCP config",
            ))  # fmt: skip
    results += data_folder_results(agent_id, repo, manifest.owns)
    breaches = standalone_breaches(repo, manifest.owns)
    for where, needle in breaches[:MAX_BREACHES]:
        results.append(Result(
            AREA, AMBER, f"{agent_id}: {where} names {needle!r} (standalone contract)",
            fix="read it from the repo's own config instead",
        ))  # fmt: skip
    if len(breaches) > MAX_BREACHES:
        results.append(Result(
            AREA, AMBER, f"{agent_id}: {len(breaches) - MAX_BREACHES} more breaches",
        ))  # fmt: skip
    if not results:
        results.append(Result(AREA, GREEN, f"{agent_id}: manifest in step"))
    return results


def data_folder_results(agent_id: str, repo: Path, owns: tuple) -> list:
    """Problems with a repo's private `data/`, when its manifest owns one.

    Missing: the agent runs without its accounts, orgs or procedures.
    Not git-ignored: the next commit can publish them.
    """
    if PRIVATE_DATA not in owns:
        return []
    folder = repo / PRIVATE_DATA
    if not folder.is_dir():
        shapes = repo / EXAMPLE_DATA
        hint = (
            f"copy the shapes in {shapes} into it and fill them in"
            if shapes.is_dir()
            else "fill it in"
        )
        return [Result(
            AREA, AMBER, f"{agent_id}: owns {PRIVATE_DATA}/, but {folder} is missing",
            fix=f"mkdir {folder}, then {hint}",
        )]  # fmt: skip
    leak = data_leak(repo, PRIVATE_DATA)
    if leak:
        return [Result(
            AREA, RED, f"{agent_id}: {PRIVATE_DATA}/ holds private data, but {leak}",
            fix=f"add `{PRIVATE_DATA}/` to {repo / '.gitignore'}; if git tracks it, "
            f"git -C {repo} rm -r --cached {PRIVATE_DATA}",
        )]  # fmt: skip
    return []


def _git(repo: Path, *args: str):
    try:
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True, text=True, timeout=10, check=False,
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return None


def data_leak(repo: Path, rel: str) -> str | None:
    """Why git could publish `rel/`, or None (ignored and untracked, or no git)."""
    tracked = _git(repo, "ls-files", "--", rel)
    if tracked is None or tracked.returncode != 0:
        return None  # not a git repo, or git failed: nothing to say
    if tracked.stdout.strip():
        return "git tracks files in it"
    # --no-index: judge the rules alone, whatever the index holds.
    ignored = _git(repo, "check-ignore", "-q", "--no-index", rel + "/")
    if ignored is not None and ignored.returncode == 1:
        return "git does not ignore it"
    return None


def mcp_servers(repo: Path) -> set:
    """MCP server names configured for the repo, its folder and its parents.

    Claude Code's `.mcp.json` and OpenCode's `opencode.json` both count:
    OpenCode reads config upwards from the session folder.
    """
    names: set = set()
    for folder in (repo, *repo.parents):
        for filename, key in ((".mcp.json", "mcpServers"), ("opencode.json", "mcp")):
            try:
                data = json.loads((folder / filename).read_text())
            except (OSError, ValueError):
                continue
            servers = data.get(key) if isinstance(data, dict) else None
            if isinstance(servers, dict):
                names.update(servers)
    return names


def standalone_breaches(repo: Path, owns: tuple = ()) -> list:
    """[(`file:line`, needle)] for each line naming the engine or instance.

    The manifest itself and the folders it `owns` (user data) are skipped.
    """
    # recruit.py writes the gate's hook paths there, git-ignored.
    skipped = {repo / agent_manifest.FILENAME, repo / ".claude/settings.local.json"}
    owned = [repo / folder for folder in owns]
    found = []
    for path in sorted(_files(repo)):
        if path in skipped or any(o == path or o in path.parents for o in owned):
            continue
        try:
            lines = path.read_text().splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        for number, line in enumerate(lines, 1):
            for needle in BREACHES:
                if needle in line:
                    found.append((f"{path.relative_to(repo)}:{number}", needle))
                    break
    return found


def _files(repo: Path):
    for path in repo.rglob("*"):
        rel = path.relative_to(repo).parts
        if any(part in SKIP_DIRS for part in rel):
            continue
        # A nested worktree or repo (its own `.git`) is another checkout,
        # scanned on its own if it is an agent; a linked skill belongs to
        # its own repo, not this one.
        if any((repo / Path(*rel[:i]) / ".git").exists() for i in range(1, len(rel))):
            continue
        if any((repo / Path(*rel[: i + 1])).is_symlink() for i in range(len(rel))):
            continue
        if path.is_file() and path.suffix in SCAN_SUFFIXES:
            try:
                if path.stat().st_size <= SCAN_MAX_BYTES:
                    yield path
            except OSError:
                continue
