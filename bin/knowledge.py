# ----------------------------------------------------------------------------
#  FILE     knowledge.py
#  PURPOSE  Read and propose changes to an org's approved Markdown knowledge.
#  PART OF  retinue
#  CREATED  2026-11-16
# ----------------------------------------------------------------------------
#  WHY      Agents retype standards and decisions from memory, or edit an
#           org's documents they were never granted. One contract gives them
#           `search`, `read` and `propose` over the org's Markdown, and
#           proposals are drafts: the approved file never changes here.
#  READ     Git Markdown is the wiki. A project is an org; its roots come
#           from `orgs.<org>.knowledge` in instance.json, and an org that
#           names none has no project. A document id is the path
#           under the repo root, e.g. `acme/docs/CLAUDE.md`.
#  READ     The revision is a hash of the bytes read, so `propose` refuses a
#           document that changed since the agent read it (optimistic
#           concurrency). No index file, no database: nothing to go stale.
#  GOTCHA   The OpenCode plugin (gate/opencode/knowledge.ts) only transports:
#           it sends one JSON request to `knowledge.py api`. Every rule
#           lives here, so tools and shells obey the same ones.
#  GOTCHA   Runs on system python3 (3.10): stdlib only.
# ----------------------------------------------------------------------------
"""Markdown knowledge contract: search, read a section, propose an update.

Usage:
    python3 bin/knowledge.py api                     # one JSON request on stdin
    python3 bin/knowledge.py projects                # orgs and their roots
    python3 bin/knowledge.py search <project> "<query>" [--limit N]
    python3 bin/knowledge.py read <project> <document> [--heading H]
    python3 bin/knowledge.py propose <project> <document> --revision R --change F

`propose` writes a draft under the instance's proposal folder and prints its
path; it never edits the document. The operator (or a later change) applies
it after review.
"""

import argparse
import difflib
import hashlib
import json
import logging
import os
import re
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import instance
import product
from grants import agent_for_dir

logger = logging.getLogger("knowledge")

# Set by delegate.py and the routine runner: the agent whose run this is.
AGENT_ENV = product.env("AGENT")
MAX_LIMIT = 50
DEFAULT_LIMIT = 10
SNIPPET_CHARS = 200
MAX_BYTES = 1_000_000
SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", ".obsidian", ".claude"}
MARKDOWN = (".md", ".mdx")
HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
FENCE = re.compile(r"^\s*(```|~~~)")
WORD = re.compile(r"[\w.+-]+", re.UNICODE)


class KnowledgeError(Exception):
    """A request the contract refuses, with a code the plugin can show."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# --[ 1. where the knowledge lives ]-------------------------------------------


def roots(loaded: instance.Instance, project: str) -> list[Path]:
    """The Markdown roots of one project (an org)."""
    found = loaded.knowledge_roots(project)
    if not found:
        known = ", ".join(loaded.knowledge_projects()) or "none"
        raise KnowledgeError(
            "unknown_project",
            f"{project!r} has no knowledge roots. Projects: {known}.",
        )
    return found


def _inside(path: Path, root: Path) -> bool:
    resolved, base = path.resolve(), root.resolve()
    return resolved == base or base in resolved.parents


def document_path(loaded: instance.Instance, project: str, document: str) -> Path:
    """Resolve a document id to a file inside the project's roots.

    Raises:
        KnowledgeError: the id escapes the roots, or no such Markdown file.
    """
    if not document or "\x00" in document:
        raise KnowledgeError("bad_document", "No document id given.")
    base = loaded.repo_root()
    raw = Path(document).expanduser()
    candidate = raw if raw.is_absolute() else base / raw
    allowed = roots(loaded, project)
    if not any(_inside(candidate, root) for root in allowed):
        raise KnowledgeError(
            "outside_roots",
            f"{document} is not inside {project}'s knowledge roots.",
        )
    if candidate.suffix.lower() not in MARKDOWN:
        raise KnowledgeError("not_markdown", f"{document} is not a Markdown file.")
    if not candidate.is_file():
        raise KnowledgeError("not_found", f"{document} does not exist.")
    return candidate.resolve()


def document_id(loaded: instance.Instance, path: Path) -> str:
    """The id a caller uses for a file: its path under the repo root."""
    base = loaded.repo_root().resolve()
    resolved = path.resolve()
    return str(resolved.relative_to(base)) if _inside(resolved, base) else str(resolved)


# --[ 2. reading ]-------------------------------------------------------------


def revision(text: str) -> str:
    """A short content hash: proves the document has not changed since."""
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def read_text(path: Path) -> str:
    if path.stat().st_size > MAX_BYTES:
        raise KnowledgeError("too_large", f"{path.name} is over {MAX_BYTES} bytes.")
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise KnowledgeError("not_text", f"{path.name} is not UTF-8 text.") from exc


def headings(text: str) -> list[dict]:
    """Every heading outside a code fence, with the lines it covers."""
    found = []
    fenced = False
    lines = text.splitlines()
    for number, line in enumerate(lines):
        if FENCE.match(line):
            fenced = not fenced
            continue
        match = None if fenced else HEADING.match(line)
        if not match:
            continue
        if found:
            found[-1]["end"] = number
        found.append(
            {
                "level": len(match.group(1)),
                "title": match.group(2),
                "start": number,
                "end": len(lines),
            }
        )
    return found


def section(text: str, wanted: str) -> tuple[str, str]:
    """Return (heading title, the section's text, subsections included).

    An exact heading wins over a partial one; a partial that matches more
    than one heading is refused, so the caller narrows it.

    Raises:
        KnowledgeError: no heading matches, or more than one does.
    """
    lines = text.splitlines()
    all_heads = headings(text)
    folded = _fold(wanted.strip())
    exact = [h for h in all_heads if _fold(h["title"]) == folded]
    found = exact or [h for h in all_heads if folded in _fold(h["title"])]
    if not found:
        raise KnowledgeError("no_section", f"No heading matches {wanted!r}.")
    if len(found) > 1:
        titles = "; ".join(h["title"] for h in found[:5])
        raise KnowledgeError(
            "ambiguous_section",
            f"{wanted!r} matches {len(found)} headings ({titles}).",
        )
    head = found[0]
    end = len(lines)
    for later in all_heads:
        if later["start"] > head["start"] and later["level"] <= head["level"]:
            end = later["start"]
            break
    body = "\n".join(lines[head["start"] : end])
    return head["title"], body.rstrip() + "\n"


def read(
    loaded: instance.Instance, project: str, document: str, heading: str | None = None
) -> dict:
    """Read a whole document or one of its sections, with its revision."""
    path = document_path(loaded, project, document)
    text = read_text(path)
    result = {
        "document": document_id(loaded, path),
        "project": project,
        "revision": revision(text),
        "title": title_of(text, path),
    }
    if heading:
        result["heading"], result["text"] = section(text, heading)
    else:
        result["text"] = text
    return result


# --[ 3. searching ]-----------------------------------------------------------


def _fold(text: str) -> str:
    # Accent-folded and lowercased, so `diseno` finds `diseño`.
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def terms_of(query: str) -> list[str]:
    return [word for word in WORD.findall(_fold(query)) if len(word) > 1]


def title_of(text: str, path: Path) -> str:
    for line in text.splitlines():
        match = HEADING.match(line)
        if match and len(match.group(1)) == 1:
            return match.group(2)
    return path.stem


def markdown_files(root: Path) -> list[Path]:
    found = []
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(
            d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")
        )
        for name in sorted(files):
            if name.lower().endswith(MARKDOWN) and not name.startswith("."):
                found.append(Path(base) / name)
    return found


def _snippet(text: str, wanted: list[str]) -> tuple[int, str]:
    for number, line in enumerate(text.splitlines(), start=1):
        folded = _fold(line)
        if any(term in folded for term in wanted) and line.strip():
            line = line.strip()
            return number, line[:SNIPPET_CHARS]
    return 0, ""


def score_of(text: str, title: str, name: str, wanted: list[str]) -> int:
    body = _fold(text)
    heads = _fold(" ".join(h["title"] for h in headings(text)))
    title_folded, name_folded = _fold(title), _fold(name)
    score = 0
    for term in wanted:
        hits = body.count(term)
        if not hits:
            continue
        score += min(hits, 10)
        if term in title_folded:
            score += 10
        if term in name_folded:
            score += 5
        if term in heads:
            score += 5
    return score


def search(
    loaded: instance.Instance, project: str, query: str, limit: int = DEFAULT_LIMIT
) -> list[dict]:
    """Rank a project's Markdown by a query's terms; best first."""
    wanted = terms_of(query)
    if not wanted:
        raise KnowledgeError("empty_query", "The query has no searchable terms.")
    limit = max(1, min(int(limit or DEFAULT_LIMIT), MAX_LIMIT))
    hits = []
    for root in roots(loaded, project):
        for path in markdown_files(root):
            try:
                text = read_text(path)
            except KnowledgeError:
                continue
            title = title_of(text, path)
            score = score_of(text, title, path.name, wanted)
            if score <= 0:
                continue
            line, snippet = _snippet(text, wanted)
            hits.append(
                {
                    "document": document_id(loaded, path),
                    "project": project,
                    "title": title,
                    "revision": revision(text),
                    "score": score,
                    "line": line,
                    "snippet": snippet,
                }
            )
    hits.sort(key=lambda hit: (-hit["score"], hit["document"]))
    return hits[:limit]


# --[ 4. proposing ]-----------------------------------------------------------


def proposal_dir(loaded: instance.Instance) -> Path:
    declared = loaded.knowledge_proposals()
    for root in loaded.all_knowledge_roots():
        if _inside(declared, root):
            raise KnowledgeError(
                "bad_config",
                f"the proposal folder {declared} is inside a knowledge root.",
            )
    declared.mkdir(parents=True, exist_ok=True)
    return declared


def _slug(text: str) -> str:
    folded = re.sub(r"[^\w.-]+", "-", _fold(text)).strip("-.")
    return (folded or "document")[:60]


def propose(
    loaded: instance.Instance,
    project: str,
    document: str,
    expected_revision: str,
    change: str,
    author: str = "unknown",
) -> dict:
    """Write a proposal for a document; the document itself is untouched.

    Raises:
        KnowledgeError: stale revision, empty change, or a bad folder.
    """
    path = document_path(loaded, project, document)
    current = read_text(path)
    live = revision(current)
    if not expected_revision or expected_revision != live:
        raise KnowledgeError(
            "stale_revision",
            f"{document_id(loaded, path)} is at {live}, not {expected_revision or 'nothing'}. "
            "Read it again and redo the change on the new text.",
        )
    if not change.strip():
        raise KnowledgeError("empty_change", "The change is empty.")
    if change == current:
        raise KnowledgeError("no_change", "The change is identical to the document.")
    diff = list(
        difflib.unified_diff(
            current.splitlines(keepends=True),
            change.splitlines(keepends=True),
            fromfile=f"a/{document_id(loaded, path)}",
            tofile=f"b/{document_id(loaded, path)}",
        )
    )
    folder = proposal_dir(loaded)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = folder / f"{stamp}-{_slug(path.stem)}.md"
    counter = 2
    while target.exists():
        target = folder / f"{stamp}-{_slug(path.stem)}-{counter}.md"
        counter += 1
    header = [
        "# Proposed update",
        "",
        f"- project: {project}",
        f"- document: {document_id(loaded, path)}",
        f"- author: {author}",
        f"- created: {datetime.now(timezone.utc).isoformat()}",
        f"- expected revision: {live}",
        "",
        "## Proposed change",
        "",
        "```diff",
        "".join(diff).rstrip("\n"),
        "```",
        "",
        "## Proposed content",
        "",
        change if change.endswith("\n") else change + "\n",
    ]
    target.write_text("\n".join(header), encoding="utf-8")
    target.chmod(0o600)
    added = sum(
        1 for line in diff if line.startswith("+") and not line.startswith("+++")
    )
    removed = sum(
        1 for line in diff if line.startswith("-") and not line.startswith("---")
    )
    return {
        "proposal": str(target),
        "document": document_id(loaded, path),
        "project": project,
        "revision": live,
        "added": added,
        "removed": removed,
    }


# --[ 5. who may ask ]---------------------------------------------------------


def allowed_projects(loaded: instance.Instance, agent: str | None) -> list[str]:
    """The projects an agent may read: its own org, plus any it holds a path under.

    A roster `reads` entry naming a folder grants the projects whose roots
    all sit inside it; `~/repo` is that folder for the orchestrator, the gate
    and docs. An id the roster does not know (a session in a repo with no
    agent) keeps its own org only. No id at all is the operator, who reads
    every project.
    """
    projects = loaded.knowledge_projects()
    if not agent:
        return projects
    entry = loaded.roster["agents"].get(agent)
    if entry is None:
        org = agent.rpartition("@")[2]
        if org in projects:
            return [org]
        raise KnowledgeError("unknown_agent", f"{agent} is not in the roster.")
    reads = [
        Path(item).expanduser().resolve()
        for item in entry.get("reads") or []
        if item.startswith(("~", "/"))
    ]
    own = entry.get("org")
    allowed = []
    for project in projects:
        if project == own:
            allowed.append(project)
            continue
        project_roots = loaded.knowledge_roots(project) or []
        if all(any(_inside(root, read) for read in reads) for root in project_roots):
            allowed.append(project)
    return allowed


def check_agent(loaded: instance.Instance, agent: str | None, project: str) -> None:
    if not agent:
        return
    if project not in allowed_projects(loaded, agent):
        raise KnowledgeError(
            "not_allowed",
            f"{agent} may not read {project}'s knowledge; it holds no path under it. "
            "Ask the orchestrator for a grant or a delegation.",
        )


# --[ 6. api ]-----------------------------------------------------------------
#
# One JSON request on stdin, one JSON answer on stdout. The plugin sends
# this; nothing else in the engine reads it.

ACTIONS = ("projects", "search", "read", "propose")


def project_of(loaded: instance.Instance, document: str) -> str:
    """The one project whose roots hold a document id, else "".

    Search returns ids under the repo root, so a read or a proposal that
    passes such an id back needs no project of its own.
    """
    if not document:
        return ""
    path = Path(document)
    if not path.is_absolute():
        path = loaded.repo_root() / path
    path = path.resolve()
    found = [
        project
        for project in loaded.knowledge_projects()
        if any(
            _inside(path, Path(root).resolve())
            for root in loaded.knowledge_roots(project) or []
        )
    ]
    return found[0] if len(found) == 1 else ""


def handle(loaded: instance.Instance, request: dict) -> dict:
    action = request.get("action")
    if action not in ACTIONS:
        raise KnowledgeError("bad_action", f"Unknown action {action!r}.")
    if action == "projects":
        return {
            "projects": [
                {
                    "project": project,
                    "roots": [
                        str(root) for root in loaded.knowledge_roots(project) or []
                    ],
                }
                for project in loaded.knowledge_projects()
            ]
        }
    # The plugin sends the session's folder, never an agent id the model
    # chose; a folder with no agent is the operator's own session.
    agent = request.get("agent")
    directory = request.get("directory")
    if directory and not agent:
        agent = agent_for_dir(Path(str(directory)), loaded.roster)
    project = request.get("project") or ""
    if not project and action in ("read", "propose"):
        project = project_of(loaded, str(request.get("document") or ""))
    if not project:
        raise KnowledgeError(
            "no_project",
            "Name the project (an org). Projects: "
            + (", ".join(loaded.knowledge_projects()) or "none")
            + ".",
        )
    check_agent(loaded, agent, project)
    if action == "search":
        return {
            "hits": search(
                loaded, project, request.get("query") or "", request.get("limit")
            )
        }
    if action == "read":
        return read(
            loaded, project, request.get("document") or "", request.get("heading")
        )
    return propose(
        loaded,
        project,
        request.get("document") or "",
        request.get("expected_revision") or "",
        request.get("change") or "",
        agent or "unknown",
    )


def api(payload: str) -> dict:
    """Answer one JSON request; every refusal is an error code, not a crash."""
    try:
        request = json.loads(payload or "{}")
        if not isinstance(request, dict):
            raise KnowledgeError("bad_request", "The request must be an object.")
        loaded = instance.current()
        if loaded is None:
            raise KnowledgeError("no_instance", "No instance is configured.")
        return handle(loaded, request)
    except KnowledgeError as exc:
        return {"error": exc.message, "code": exc.code}
    except json.JSONDecodeError:
        return {"error": "The request is not JSON.", "code": "bad_json"}


# --[ 7. command line ]--------------------------------------------------------


def _print_result(result: dict, command: str) -> None:
    if command == "search":
        if not result["hits"]:
            sys.stdout.write("No matches.\n")
            return
        for hit in result["hits"]:
            sys.stdout.write(
                f"{hit['document']} (score {hit['score']}, {hit['revision']})\n"
                f"  {hit['title']}\n"
                f"  line {hit['line']}: {hit['snippet']}\n"
            )
        return
    if command == "projects":
        for item in result["projects"]:
            sys.stdout.write(f"{item['project']}: {', '.join(item['roots'])}\n")
        return
    if command == "read":
        sys.stdout.write(
            f"{result['document']} ({result['revision']})\n\n" + result["text"]
        )
        return
    sys.stdout.write(
        f"proposal {result['proposal']}\n"
        f"{result['document']} at {result['revision']}: "
        f"+{result['added']} -{result['removed']} lines. The document is unchanged.\n"
    )


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "api":
        sys.stdout.write(json.dumps(api(sys.stdin.read())) + "\n")
        return 0
    parser = argparse.ArgumentParser(description="Markdown knowledge contract.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("projects", help="list the projects and their roots")
    finding = commands.add_parser("search", help="rank a project's Markdown by a query")
    finding.add_argument("project")
    finding.add_argument("query")
    finding.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    reading = commands.add_parser("read", help="read a document or one section")
    reading.add_argument("project")
    reading.add_argument("document")
    reading.add_argument("--heading", default=None)
    proposing = commands.add_parser(
        "propose", help="draft an update; never edits the doc"
    )
    proposing.add_argument("project")
    proposing.add_argument("document")
    proposing.add_argument("--revision", required=True)
    proposing.add_argument(
        "--change", required=True, help="file with the proposed content"
    )
    proposing.add_argument("--author", default=None)
    args = parser.parse_args(argv)
    request: dict = {"action": args.command}
    if args.command == "search":
        request.update(project=args.project, query=args.query, limit=args.limit)
    elif args.command == "read":
        request.update(
            project=args.project, document=args.document, heading=args.heading
        )
    elif args.command == "propose":
        author = args.author or os.environ.get(AGENT_ENV)
        request.update(
            project=args.project,
            document=args.document,
            expected_revision=args.revision,
            change=Path(args.change).expanduser().read_text(encoding="utf-8"),
        )
        if author:
            request["agent"] = author
    loaded = instance.current_or_exit()
    try:
        result = handle(loaded, request)
    except KnowledgeError as exc:
        logger.error("%s", exc.message)
        return 1
    _print_result(result, args.command)
    return 0


if __name__ == "__main__":
    sys.exit(main())
