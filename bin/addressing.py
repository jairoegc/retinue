# ----------------------------------------------------------------------------
#  FILE     addressing.py
#  PURPOSE  Turn a name or a folder into an agent: roster or implicit.
#  PART OF  retinue
#  CREATED  2026-11-20
# ----------------------------------------------------------------------------
#  WHY      Spawn, mail and delegation each took names their own way, and
#           only roster agents had an identity. Every repo under an org
#           folder is an agent (`<repo>@<org>`), and one resolver answers
#           "who is this" for all of them (agent-addressing spec).
#  READ     Identity only. Grants, providers and tools still come from the
#           roster record, so an implicit agent has none of them: it can be
#           spawned and mailed, never delegated to.
#  GOTCHA   mailbox.py imports this on system python3 (3.10): stdlib only.
# ----------------------------------------------------------------------------
"""Agent names and folders.

Name forms, tried in this order:
    /abs/path or ~/path     a folder under an org folder
    <org>/<repo>            resolved from the repo root, never the caller's folder
    <repo>@<org>            an exact id, roster or implicit
    <repo>                  in the caller's org, else unique in the allowed orgs
"""

from dataclasses import dataclass
from pathlib import Path

FORMS = (
    "a full id (<repo>@<org>), a short id (<repo>), <org>/<repo>, "
    "or an absolute path to the agent's folder"
)


class AddressError(Exception):
    """A name that names no agent, or more than one; the text says which."""


@dataclass(frozen=True)
class Address:
    id: str
    home: Path
    org: str | None
    implicit: bool
    # The folder that was named or looked up: the home, a subfolder of it, or
    # a worktree of its repo. Spawn opens here; identity is `id`.
    folder: Path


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


class Directory:
    """Who is who: the roster, plus every folder directly under an org folder."""

    def __init__(self, roster: dict, repo_root, orgs) -> None:
        self.roster = roster
        self.root = canonical(repo_root)
        known = set(orgs or ())
        known.update(
            a.get("org") for a in roster.get("agents", {}).values() if a.get("org")
        )
        self.orgs = sorted(known)
        # Longest home first, so a home nested in another names the inner one.
        self._homes = sorted(
            (
                (canonical(a["home"]), agent_id, a.get("org"))
                for agent_id, a in roster.get("agents", {}).items()
                if a.get("home")
            ),
            key=lambda item: len(item[0].parts),
            reverse=True,
        )

    @classmethod
    def from_instance(cls, loaded) -> "Directory":
        return cls(loaded.roster, loaded.repo_root(), loaded.data.get("orgs", {}))

    # ---- folders ----

    def _roster_home(self, path: Path) -> Address | None:
        for home, agent_id, org in self._homes:
            if path == home or home in path.parents:
                return Address(agent_id, home, org, False, path)
        return None

    def _repo_of(self, path: Path) -> tuple[str, Path] | None:
        """(org, repo folder) for a path under an org folder, or None."""
        try:
            parts = path.relative_to(self.root).parts
        except ValueError:
            return None
        if len(parts) < 2 or parts[0] not in self.orgs:
            return None
        top = self.root / parts[0] / parts[1]
        if not top.is_dir():
            return None
        repo = canonical(main_repo(top))
        # A worktree of a repo in another org is still named for its own folder.
        if repo.parent != self.root / parts[0]:
            repo = top
        # Hidden folders are nobody, except a dev task's `.wt-<repo>-<branch>`.
        if repo.name.startswith("."):
            return None
        return parts[0], repo

    def folder_agent(self, path) -> Address | None:
        """The agent a folder belongs to: a roster home, or `<repo>@<org>`."""
        path = canonical(path)
        found = self._roster_home(path)
        if found:
            return found
        located = self._repo_of(path)
        if located is None:
            return None
        org, repo = located
        # A worktree of a roster repo belongs to that roster agent.
        found = self._roster_home(repo)
        if found:
            return Address(found.id, found.home, found.org, False, path)
        return Address(f"{repo.name}@{org}", repo, org, True, path)

    # ---- names ----

    def by_id(self, name: str) -> Address | None:
        """The agent with this exact full id, roster or implicit, or None."""
        return self._by_id(name)

    def _by_id(self, name: str) -> Address | None:
        record = self.roster.get("agents", {}).get(name)
        if record is not None:
            home = canonical(record["home"]) if record.get("home") else self.root
            return Address(name, home, record.get("org"), False, home)
        repo, at, org = name.rpartition("@")
        if not at or not repo or "/" in repo or org not in self.orgs:
            return None
        folder = self.root / org / repo
        if not folder.is_dir():
            return None
        found = self.folder_agent(folder)
        return found if found and found.id == name else None

    def _short(self, name: str, orgs) -> list:
        found: dict = {}
        for org in orgs:
            hit = self._by_id(f"{name}@{org}")
            if hit is None and (self.root / org / name).is_dir():
                hit = self.folder_agent(self.root / org / name)
            if hit is not None:
                found.setdefault(hit.id, hit)
        return list(found.values())

    def resolve(
        self,
        name: str,
        *,
        caller_org: str | None = None,
        allow_orgs=None,
    ) -> Address:
        """The agent a name means, in any of the four forms.

        Args:
            caller_org: completes a short id first.
            allow_orgs: where a short id may be looked up otherwise; every
                known org when None.

        Raises:
            AddressError: the name matches no agent, or more than one.
        """
        name = (name or "").strip()
        if not name:
            raise AddressError(f"Name an agent: {FORMS}.")
        if name.startswith(("/", "~")):
            found = self.folder_agent(name)
            if found is None or not canonical(name).is_dir():
                raise AddressError(
                    f"{name!r} is not a folder under an org folder in {self.root}."
                )
            return found
        if "/" in name and "@" not in name:
            org, _, repo = name.partition("/")
            folder = self.root / org / repo
            if org in self.orgs and repo and folder.is_dir():
                found = self.folder_agent(folder)
                if found is not None:
                    return found
            raise AddressError(f"{name!r} names no agent. Use {FORMS}.")
        found = self._by_id(name)
        if found is not None:
            return found
        if "@" in name:
            raise AddressError(f"{name!r} names no agent. Use {FORMS}.")
        if caller_org:
            hits = self._short(name, [caller_org])
            if len(hits) == 1:
                return hits[0]
        orgs = (
            self.orgs
            if allow_orgs is None
            else [o for o in self.orgs if o in allow_orgs]
        )
        hits = self._short(name, orgs)
        if len(hits) == 1:
            return hits[0]
        if hits:
            ids = ", ".join(sorted(h.id for h in hits))
            raise AddressError(
                f"{name!r} matches more than one agent: {ids}. Name one by its full id."
            )
        raise AddressError(f"{name!r} names no agent. Use {FORMS}.")
