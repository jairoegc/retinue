# ----------------------------------------------------------------------------
#  FILE     learn.py
#  PURPOSE  Mechanics of the learn skill: classify, commit, review, file.
#  PART OF  retinue
#  CREATED  2026-10-23
# ----------------------------------------------------------------------------
#  WHY      The skill decides what the lessons are; this file does the parts
#           that must not depend on a model's mood: the gate's verdict, the
#           branch, the worktree, the merge, the issue filing.
#  READ     Lessons land only in retinue repos (the personal org's agents and
#           the instance), never in a developer's repo. Nothing here pushes;
#           filing an issue is a gated external write the hook intercepts.
#  GOTCHA   Commits go to a worktree, not the repo's checkout: other sessions
#           share these checkouts and switching one under them lost work once.
# ----------------------------------------------------------------------------
"""Learn helpers.

Usage:
    python3 bin/learn.py classify "<lesson>"...        # JSON: kept, dropped
    python3 bin/learn.py commit <repo> "<line>"...
    python3 bin/learn.py review                        # open learn branches
    python3 bin/learn.py merge <repo> <branch>
    python3 bin/learn.py drop <repo> <branch>
    python3 bin/learn.py install <repo>
    python3 bin/learn.py draft "<title>" "<body>" [label...]
    python3 bin/learn.py file <draft>
"""

import argparse
import json
import logging
import re
import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path

import instance
from runtime import DelegationError

logger = logging.getLogger("learn")

DATA_CLASSES = ("public", "internal", "client", "personal", "secret")
KEPT_CLASSES = ("public", "internal")
LEARN_PREFIX = "learn-"
LEARNED = "LEARNED.md"
IMPORT_LINE = "@LEARNED.md"
ISSUES_DIR = "engine-issues"
SECONDS_PER_DAY = 86400


class LearnError(Exception):
    """A learn step that must not go on."""


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=check
    )


# --[ 1. commit to a learn branch ]--------------------------------------------
#
# One worktree per repo, `../.wt-<repo>-learn`, on the open learn branch. A
# second run appends to the branch that is already open, so unreviewed lines
# never spread over several branches.


def worktree_for(repo: Path) -> Path:
    return repo.parent / f".wt-{repo.name}-learn"


def open_learn_worktree(repo: Path, today: date, base: str) -> Path:
    tree = worktree_for(repo)
    if tree.is_dir():
        return tree
    branch = f"{LEARN_PREFIX}{today:%Y%m%d}"
    exists = git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}",
                 check=False).returncode == 0  # fmt: skip
    if exists:
        git(repo, "worktree", "add", "-q", str(tree), branch)
    else:
        git(repo, "worktree", "add", "-q", "-b", branch, str(tree), base)
    return tree


def commit_lines(repo: Path, lines: list, today: date, base: str = "dev") -> Path:
    """Append lines to LEARNED.md on the repo's open learn branch and commit.

    Returns:
        The worktree the branch is checked out in.
    """
    tree = open_learn_worktree(repo, today, base)
    path = tree / LEARNED
    text = path.read_text() if path.exists() else "# Learned\n"
    heading = f"## {today:%Y-%m-%d}"
    if heading not in text:
        text = text.rstrip("\n") + f"\n\n{heading}\n\n"
    else:
        text = text.rstrip("\n") + "\n"
    text += "".join(f"- {line}\n" for line in lines)
    path.write_text(text)
    git(tree, "add", LEARNED)
    git(tree, "commit", "-q", "-m", f"docs: learned {len(lines)} line(s)")
    return tree


# --[ 2. review, merge, drop ]--------------------------------------------------


def learn_branches(repo: Path) -> list:
    out = git(repo, "branch", "--list", f"{LEARN_PREFIX}*", "--format=%(refname:short)")
    return [name for name in out.stdout.split() if name]


def branch_lines(repo: Path, branch: str, base: str) -> list:
    diff = git(repo, "diff", f"{base}...{branch}", "--", LEARNED).stdout
    return [
        line[1:].removeprefix("- ")
        for line in diff.splitlines()
        if line.startswith("+- ")
    ]


def branch_age_days(repo: Path, branch: str, now: float) -> float:
    stamp = float(git(repo, "log", "-1", "--format=%ct", branch).stdout.strip())
    return (now - stamp) / SECONDS_PER_DAY


def list_open(repos: list, base: str = "dev", now: float | None = None) -> list:
    """Every open learn branch across `repos`, with its lines and age in days."""
    now = time.time() if now is None else now
    return [
        {
            "repo": repo,
            "branch": branch,
            "lines": branch_lines(repo, branch, base),
            "age_days": branch_age_days(repo, branch, now),
        }
        for repo in repos
        for branch in learn_branches(repo)
    ]


def remove_branch(repo: Path, branch: str) -> None:
    tree = worktree_for(repo)
    if tree.is_dir():
        git(repo, "worktree", "remove", "--force", str(tree))
    git(repo, "branch", "-D", branch)


def merge_branch(repo: Path, branch: str, base: str = "dev") -> None:
    """Merge a reviewed learn branch into `base` and clean up.

    Raises:
        LearnError: the checkout isn't on `base`; it is never switched here.
    """
    current = git(repo, "branch", "--show-current").stdout.strip()
    if current != base:
        raise LearnError(
            f"{repo} is on {current}, not {base}; switch it yourself, then merge."
        )
    git(repo, "merge", "--no-ff", "-q", branch, "-m", f"Merge {branch} into {base}")
    remove_branch(repo, branch)


def drop_branch(repo: Path, branch: str) -> None:
    remove_branch(repo, branch)


# --[ 3. gate classification ]--------------------------------------------------
#
# Lessons are prose, so a word list can't tell a client's invoice format from
# a rule about invoices. The gate judges; whatever it doesn't clearly class is
# treated as secret and dropped.


def classification_prompt(lines: list) -> str:
    # Classified by what a line reveals, not by who owns the repo: the repos
    # are the operator's own, so "ownership" would class every line personal.
    numbered = "\n".join(f"{n}. {line}" for n, line in enumerate(lines, start=1))
    return (
        "Classify each lesson before it is written into the operator's own "
        "retinue repos. Judge what the line itself reveals: `public` reveals "
        "nothing sensitive; `internal` describes the retinue's own tooling, "
        "procedures or behaviour and nothing about any company, client or "
        "person; `client` names or exposes a company's or client's data; "
        "`personal` exposes details about a person; `secret` is a credential "
        "or key. Answer one line per lesson, "
        f"`N: CLASS <{'|'.join(DATA_CLASSES)}>`.\n\n{numbered}"
    )


def parse_classes(answer: str, count: int) -> list:
    found = {}
    pattern = rf"^\s*(\d+)\s*:\s*CLASS\s+({'|'.join(DATA_CLASSES)})\b"
    for match in re.finditer(pattern, answer, re.MULTILINE | re.IGNORECASE):
        found[int(match.group(1))] = match.group(2).lower()
    return [found.get(n, "secret") for n in range(1, count + 1)]


def classify(lines: list, ask) -> tuple:
    """Split lines into (kept, [(dropped line, class)]) by the gate's verdict.

    Args:
        lines: candidate lessons.
        ask: sends the prompt to the gate, returns its answer.

    Raises:
        LearnError: the gate can't be reached; nothing may be written then.
    """
    try:
        answer = ask(classification_prompt(lines))
    except DelegationError as exc:
        raise LearnError(f"The gate could not be reached: {exc}") from exc
    classes = parse_classes(answer, len(lines))
    kept = [line for line, cls in zip(lines, classes) if cls in KEPT_CLASSES]
    dropped = [(l, c) for l, c in zip(lines, classes) if c not in KEPT_CLASSES]
    return kept, dropped


# --[ 4. install ]--------------------------------------------------------------
#
# The skill link itself is the roster's `skills: ["learn"]` plus
# link_skills.py. This adds the half the link can't: the import.


def main_repo(path: Path) -> Path:
    """The repo a worktree belongs to; a plain checkout is its own."""
    common = git(
        path, "rev-parse", "--path-format=absolute", "--git-common-dir", check=False
    )
    if common.returncode:
        return path
    return Path(common.stdout.strip()).parent


def install(home: Path, roster: dict, catalog: dict) -> None:
    """Make a retinue repo load its learned lines.

    Raises:
        LearnError: the folder is a developer's repo or no roster agent's home.
    """
    owner = main_repo(home)
    agent = next(
        (
            a
            for a in roster["agents"].values()
            if Path(a["home"]).expanduser().resolve() == owner.resolve()
        ),
        None,
    )
    if agent is None:
        raise LearnError(f"{owner} is not a roster agent's home.")
    if catalog[agent["role"]].devtask:
        raise LearnError(
            f"{home} is a developer's repo; it learns by its company's rules."
        )
    home = home.resolve()
    rules = home / "CLAUDE.md"
    text = rules.read_text() if rules.exists() else ""
    if IMPORT_LINE not in text.splitlines():
        rules.write_text(text.rstrip("\n") + f"\n\n{IMPORT_LINE}\n")
    learned = home / LEARNED
    if not learned.exists():
        learned.write_text("# Learned\n")


def retinue_repos(roster: dict, orchestrator_id: str, catalog: dict) -> list:
    """Homes of the personal org's agents: the instance and its own agents."""
    org = orchestrator_id.partition("@")[2]
    return [
        Path(a["home"]).expanduser()
        for a in roster["agents"].values()
        if a.get("org") == org and not catalog[a["role"]].devtask
    ]


# --[ 5. engine issues ]--------------------------------------------------------


def slugify(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60]


def write_draft(
    home: Path, title: str, body: str, labels: list, today: date, deny: list
) -> Path:
    """Write an engine issue draft in the instance.

    Raises:
        LearnError: the text names a deny-listed word; nothing is written.
    """
    for word in deny:
        if re.search(rf"\b{re.escape(word)}\b", f"{title}\n{body}", re.IGNORECASE):
            raise LearnError(
                f"The draft names {word!r}, which never leaves the instance."
            )
    folder = home / ISSUES_DIR
    folder.mkdir(exist_ok=True)
    path = folder / f"{today:%Y-%m-%d}-{slugify(title)}.md"
    path.write_text(f"# {title}\n\nlabels: {', '.join(labels)}\n\n{body}\n")
    return path


def gh_create(command: list) -> str:
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    if done.returncode:
        raise LearnError(f"gh failed: {done.stderr.strip()[-300:]}")
    return done.stdout


def file_draft(path: Path, repo_slug: str, run=gh_create) -> Path:
    """Create the issue for a draft and move the draft to `filed/` with its URL.

    The call is an external write: the gate blocks it until the operator's
    `approve <id>`, and the retried identical call files it.
    """
    lines = path.read_text().splitlines()
    title = lines[0].removeprefix("# ")
    labels = next(
        (l.removeprefix("labels:").strip() for l in lines if l.startswith("labels:")),
        "",
    )
    body = "\n".join(lines[3:]).strip()
    command = [
        "gh",
        "issue",
        "create",
        "-R",
        repo_slug,
        "--title",
        title,
        "--body",
        body,
    ]
    if labels:
        command += ["--label", labels]
    url = run(command).strip()
    filed = path.parent / "filed" / path.name
    filed.parent.mkdir(exist_ok=True)
    filed.write_text(path.read_text() + f"\nIssue: {url}\n")
    path.unlink()
    return filed


def engine_issue_repo(engine: Path) -> str:
    """`owner/name` of the engine's own remote: where its issues are filed."""
    url = git(engine, "remote", "get-url", "origin").stdout.strip()
    return re.sub(r"(\.git)?$", "", url.split("github.com/")[-1])


# --[ 6. command line ]---------------------------------------------------------


def main(argv: list) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="learn.py")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("classify").add_argument("lines", nargs="+")
    commit_p = sub.add_parser("commit")
    commit_p.add_argument("repo")
    commit_p.add_argument("lines", nargs="+")
    sub.add_parser("review")
    for action in ("merge", "drop"):
        p = sub.add_parser(action)
        p.add_argument("repo")
        p.add_argument("branch")
    sub.add_parser("install").add_argument("repo")
    draft_p = sub.add_parser("draft")
    draft_p.add_argument("title")
    draft_p.add_argument("body")
    draft_p.add_argument("labels", nargs="*")
    sub.add_parser("file").add_argument("draft")
    args = parser.parse_args(argv)

    loaded = instance.current_or_exit()
    roster = loaded.roster
    try:
        if args.action == "classify":
            from delegate import delegate

            gate = loaded.service("gate")["agent"]
            kept, dropped = classify(args.lines, lambda prompt: delegate(gate, prompt))
            sys.stdout.write(json.dumps({"kept": kept, "dropped": dropped}) + "\n")
        elif args.action == "commit":
            tree = commit_lines(
                Path(args.repo).expanduser(), args.lines, today_local(loaded)
            )
            sys.stdout.write(f"{tree}\n")
        elif args.action == "review":
            repos = retinue_repos(roster, loaded.orchestrator["id"], loaded.catalog)
            for entry in list_open(repos):
                sys.stdout.write(
                    f"{entry['repo']} {entry['branch']} {entry['age_days']:.0f}d\n"
                    + "".join(f"  - {line}\n" for line in entry["lines"])
                )
        elif args.action == "merge":
            merge_branch(Path(args.repo).expanduser(), args.branch)
        elif args.action == "drop":
            drop_branch(Path(args.repo).expanduser(), args.branch)
        elif args.action == "install":
            install(Path(args.repo).expanduser(), roster, loaded.catalog)
        elif args.action == "draft":
            deny = deny_words(loaded.home)
            path = write_draft(
                loaded.home,
                args.title,
                args.body,
                args.labels,
                today_local(loaded),
                deny,
            )
            sys.stdout.write(f"{path}\n")
        else:
            repo_slug = engine_issue_repo(instance.ENGINE_HOME)
            sys.stdout.write(f"{file_draft(Path(args.draft), repo_slug)}\n")
    except (LearnError, DelegationError) as exc:
        logger.error("%s", exc)
        return 1
    except subprocess.CalledProcessError as exc:
        logger.error("git failed: %s", (exc.stderr or "").strip())
        return 1
    return 0


def today_local(loaded) -> date:
    return datetime.now(loaded.timezone()).date()


def deny_words(home: Path) -> list:
    path = home / "deny-list.txt"
    if not path.exists():
        return []
    return [
        line.strip()
        for line in path.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
