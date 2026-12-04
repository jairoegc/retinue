# ----------------------------------------------------------------------------
#  FILE     publish.py
#  PURPOSE  The publish gate: check a repo for leaks, export it as one commit.
#  PART OF  retinue
#  CREATED  2026-11-21
# ----------------------------------------------------------------------------
#  READ     The deny-list lives in the private instance and never leaves it:
#           a finding names the text that matched, never the list's entry.
#           export never pushes; publishing is a separate, gated step.
# ----------------------------------------------------------------------------
"""The publish gate: leak check and single-commit export.

Usage:
    python3 bin/publish.py check <repo> [--casts] [--json]
    python3 bin/publish.py export <repo> <dest> [--casts] [--json]

check scans the repo's git-tracked files (text by line, binaries by their
printable strings) and every path name, against the instance's
deny-list.txt and the structural rules (home paths, emails, IPv4
addresses). --casts allows the deny-list's `cast:` entries (persona names
are a cast's content). Exit 0 when clean, 1 on findings, 2 when it cannot
run.

export copies the tracked tree of a repo listed in the instance's
`publish.allowed` into an empty <dest>, checks the copy, and only when it is
clean makes one commit there ("Initial public release") with the identity in
`publish.identity`. The commit's author, committer and message are checked
too. It never pushes.
"""

import ipaddress
import json
import logging
import os
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

import instance

logger = logging.getLogger("publish")

DENY_FILE = "deny-list.txt"
CAST_PREFIX = "cast:"
REGEX_PREFIX = "re:"
COMMIT_MESSAGE = "Initial public release"

# --[ the deny-list ]----------------------------------------------------------
#
# One entry per line; `#` starts a comment line. A plain line is a word,
# matched whole and case-insensitively. `re:<regex>` is a pattern used as is,
# case-insensitively. A `cast:` prefix (also `cast:re:`) marks an entry that
# is a cast's own content: denied in the engine, allowed in the casts repo.


class PublishError(Exception):
    """The gate cannot run: no deny-list, a bad entry, a refused export."""


@dataclass(frozen=True)
class DenyEntry:
    text: str
    cast: bool = False
    regex: bool = False


def parse_deny_list(text: str) -> list:
    """Every DenyEntry of a deny-list's text, in order."""
    entries = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        cast = line.startswith(CAST_PREFIX)
        line = line.removeprefix(CAST_PREFIX).strip()
        regex = line.startswith(REGEX_PREFIX)
        if regex:
            line = line.removeprefix(REGEX_PREFIX)
            try:
                re.compile(line)
            except re.error as exc:
                # The line number only: the entry itself stays private.
                raise PublishError(f"deny-list line {number}: bad regex ({exc})")
        if line:
            entries.append(DenyEntry(line, cast, regex))
    return entries


def read_deny_list(path: Path) -> list:
    try:
        return parse_deny_list(path.read_text())
    except OSError as exc:
        raise PublishError(f"cannot read the deny-list: {exc}") from exc


def compile_entries(entries: list, in_casts: bool) -> list:
    """(entry text, compiled pattern) for every entry that applies here."""
    compiled = []
    for entry in entries:
        if in_casts and entry.cast:
            continue
        if entry.regex:
            source = entry.text
        else:
            # Lookarounds rather than \b: a word that ends in punctuation
            # still matches whole.
            source = rf"(?<!\w){re.escape(entry.text)}(?!\w)"
        compiled.append((entry.text, re.compile(source, re.IGNORECASE)))
    return compiled


def instance_home() -> Path:
    try:
        return instance.resolve_pointer(instance.DEFAULT_POINTER)
    except instance.InstanceError as exc:
        raise PublishError(f"no instance: {exc}") from exc


def deny_list_path(home: Path) -> Path:
    path = home / DENY_FILE
    if not path.is_file():
        raise PublishError(
            f"no {DENY_FILE} in the instance: the gate refuses to run without one"
        )
    return path


# --[ structural rules ]-------------------------------------------------------
#
# Leaks that need no word in the deny-list. Each rule yields the matched text
# unless it is one of the allowed forms.

# Written so that this module does not flag itself.
HOME_PATH = re.compile(
    r"(?:/(?:home|Users)/|[A-Za-z]:\\{1,2}Users\\{1,2})([^/\\\s\"'`]+)"
)
PLACEHOLDER_USERS = {
    "user", "username", "you", "me", "example", "runner", "name", "operator",
    "someone", "...",
}  # fmt: skip
PLACEHOLDER_STARTS = ("<", "$", "{", "*", "%")

EMAIL = re.compile(
    r"(?<![\w.%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b"
)
ALLOWED_EMAIL_DOMAINS = ("example.com", "example.org", "example.net")
# RFC 2606 reserved top-level names.
ALLOWED_EMAIL_TLDS = (".example", ".test", ".invalid", ".localhost")
# `@notes.md` (an import), `job@x.service` (a systemd template unit): file
# names, not addresses.
FILE_SUFFIXES = (
    ".md", ".service", ".timer", ".socket", ".target", ".path", ".json",
    ".txt", ".py", ".ts", ".js", ".toml", ".yaml", ".yml", ".sh",
)  # fmt: skip

IPV4 = re.compile(r"(?<![\d.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?!\.?\d)")
ALLOWED_NETWORKS = tuple(
    ipaddress.ip_network(n)
    for n in (
        "127.0.0.0/8", "0.0.0.0/32",
        "192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24",
    )
)  # fmt: skip


def home_path_hits(line: str) -> list:
    hits = []
    for match in HOME_PATH.finditer(line):
        name = match.group(1).rstrip(".,;:)]}>")
        # `<user>`, `$USER`, `${USER}`, `*`, `%USERNAME%`: a placeholder.
        if not name or name.startswith(PLACEHOLDER_STARTS):
            continue
        if name.lower() in PLACEHOLDER_USERS:
            continue
        hits.append(match.group(0))
    return hits


def email_allowed(address: str) -> bool:
    local, _, domain = address.lower().rpartition("@")
    if local == "noreply" or domain == "users.noreply.github.com":
        return True
    if any(domain == d or domain.endswith("." + d) for d in ALLOWED_EMAIL_DOMAINS):
        return True
    return domain.endswith(ALLOWED_EMAIL_TLDS + FILE_SUFFIXES)


def email_hits(line: str) -> list:
    return [m.group(0) for m in EMAIL.finditer(line) if not email_allowed(m.group(0))]


def ip_hits(line: str) -> list:
    hits = []
    for match in IPV4.finditer(line):
        if any(int(octet) > 255 for octet in match.groups()):
            continue
        address = ipaddress.ip_address(".".join(str(int(o)) for o in match.groups()))
        if any(address in network for network in ALLOWED_NETWORKS):
            continue
        hits.append(match.group(0))
    return hits


STRUCTURAL_RULES = (
    ("home-path", home_path_hits),
    ("email", email_hits),
    ("ip", ip_hits),
)

# --[ scanning ]---------------------------------------------------------------

PRINTABLE_RUN = re.compile(rb"[\x20-\x7e]{4,}")
BINARY_SNIFF = 8192


@dataclass(frozen=True)
class Finding:
    path: str
    where: str  # a line number, `byte <offset>` for binaries, `name`
    rule: str
    match: str

    def render(self) -> str:
        return f"{self.path}:{self.where}: {self.rule}: {self.match}"


def line_findings(path: str, where: str, text: str, compiled: list) -> list:
    found = []
    for _, pattern in compiled:
        for match in pattern.finditer(text):
            found.append(Finding(path, where, "deny-list", match.group(0)))
    for rule, hits in STRUCTURAL_RULES:
        found.extend(Finding(path, where, rule, hit) for hit in hits(text))
    return found


def file_units(full: Path) -> list:
    """(where, text) pieces of one file: lines, binary strings, link target."""
    if full.is_symlink():
        return [("link", os.readlink(full))]
    data = full.read_bytes()
    if b"\0" in data[:BINARY_SNIFF]:
        return [
            (f"byte {m.start()}", m.group(0).decode("ascii"))
            for m in PRINTABLE_RUN.finditer(data)
        ]
    text = data.decode("utf-8", errors="replace")
    return [(str(n), line) for n, line in enumerate(text.splitlines(), start=1)]


def scan(root: Path, relpaths: list, compiled: list) -> list:
    findings = []
    for rel in relpaths:
        findings.extend(line_findings(rel, "name", rel, compiled))
        full = root / rel
        if not (full.is_symlink() or full.is_file()):
            continue  # a submodule, or a tracked file deleted from the tree
        for where, text in file_units(full):
            findings.extend(line_findings(rel, where, text, compiled))
    return findings


def git(repo: Path, *args: str, env: dict | None = None) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    if result.returncode != 0:
        raise PublishError(f"git {args[0]} in {repo}: {result.stderr.strip()}")
    return result.stdout


def tracked(repo: Path) -> list:
    """(mode, relative path) of every tracked entry, from the index."""
    out = git(repo, "ls-files", "-s", "-z")
    entries = []
    for record in out.split("\0"):
        if record:
            meta, _, rel = record.partition("\t")
            entries.append((meta.split()[0], rel))
    return entries


def walked(root: Path) -> list:
    """Every file and symlink under root, relative, `.git` excluded."""
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in files + [d for d in dirs if (Path(folder) / d).is_symlink()]:
            found.append(str((Path(folder) / name).relative_to(root)))
    return sorted(found)


def load_rules(casts: bool) -> list:
    return compile_entries(read_deny_list(deny_list_path(instance_home())), casts)


def check_repo(repo: Path, casts: bool) -> list:
    compiled = load_rules(casts)
    return scan(repo, [rel for _, rel in tracked(repo)], compiled)


def summary(findings: list) -> dict:
    counts: dict = {}
    for finding in findings:
        counts[finding.rule] = counts.get(finding.rule, 0) + 1
    return dict(sorted(counts.items()))


def report(findings: list, as_json: bool, extra: dict | None = None) -> None:
    counts = summary(findings)
    if as_json:
        payload = {
            "clean": not findings,
            "counts": counts,
            "findings": [asdict(f) for f in findings],
            **(extra or {}),
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return
    for finding in findings:
        print(finding.render())
    if findings:
        parts = ", ".join(f"{rule} {n}" for rule, n in counts.items())
        print(f"{len(findings)} findings: {parts}")
    else:
        print("clean: 0 findings")


# --[ export ]-----------------------------------------------------------------


def publish_settings(home: Path) -> tuple:
    try:
        loaded = instance.load(home, lenient=True)
        return loaded.publish_allowed(), loaded.publish_identity()
    except instance.InstanceError as exc:
        raise PublishError(f"instance: {exc}") from exc


def copy_tracked(repo: Path, dest: Path) -> None:
    for mode, rel in tracked(repo):
        source, target = repo / rel, dest / rel
        if mode == "160000":
            logger.warning("skipped submodule %s", rel)
            continue
        if not (source.is_symlink() or source.is_file()):
            raise PublishError(f"tracked file missing from the tree: {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        if mode == "120000":
            os.symlink(os.readlink(source), target)
        else:
            shutil.copyfile(source, target, follow_symlinks=False)
            os.chmod(target, 0o755 if mode == "100755" else 0o644)


def commit_env(identity: dict) -> dict:
    env = dict(os.environ)
    # No global or system config: no signing, hooks or identity of the
    # operator's own may reach the public commit.
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_AUTHOR_NAME=identity["name"],
        GIT_AUTHOR_EMAIL=identity["email"],
        GIT_COMMITTER_NAME=identity["name"],
        GIT_COMMITTER_EMAIL=identity["email"],
    )
    return env


def export(repo: Path, dest: Path, casts: bool) -> list:
    """Export repo into dest as one commit; the findings that stopped it.

    Raises:
        PublishError: the repo is not allowed, dest is not empty, the
            identity is missing, or git failed.
    """
    home = instance_home()
    compiled = compile_entries(read_deny_list(deny_list_path(home)), casts)
    allowed, identity = publish_settings(home)
    resolved = repo.expanduser().resolve()
    if resolved not in allowed:
        raise PublishError(
            f"refused: {resolved} is private (not listed in publish.allowed)"
        )
    if identity is None:
        raise PublishError("refused: the instance sets no publish.identity")
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise PublishError(f"refused: {dest} exists and is not empty")
    dest.mkdir(parents=True, exist_ok=True)
    copy_tracked(resolved, dest)
    findings = scan(dest, walked(dest), compiled)
    if findings:
        return findings
    env = commit_env(identity)
    git(dest, "init", "-q", "--template=", "-b", "main", env=env)
    git(dest, "add", "-A", env=env)
    git(dest, "commit", "-q", "--no-verify", "-m", COMMIT_MESSAGE, env=env)
    meta = git(dest, "log", "-1", "--format=%an%n%ae%n%cn%n%ce%n%B", env=env)
    findings = [
        Finding("<commit>", str(n), f.rule, f.match)
        for n, line in enumerate(meta.splitlines(), start=1)
        for f in line_findings("<commit>", str(n), line, compiled)
    ]
    if findings:
        shutil.rmtree(dest / ".git")
    return findings


# --[ cli ]--------------------------------------------------------------------


def main(argv: list) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    flags = {a for a in argv if a.startswith("--")}
    args = [a for a in argv if not a.startswith("--")]
    if flags - {"--casts", "--json"} or not args:
        logger.error("%s", __doc__)
        return 2
    casts, as_json = "--casts" in flags, "--json" in flags
    try:
        if args[0] == "check" and len(args) == 2:
            findings = check_repo(Path(args[1]).expanduser(), casts)
            report(findings, as_json)
            return 1 if findings else 0
        if args[0] == "export" and len(args) == 3:
            dest = Path(args[2]).expanduser()
            findings = export(Path(args[1]), dest, casts)
            report(findings, as_json, {"dest": str(dest)})
            if findings:
                logger.error("not committed: fix the findings and export again")
                return 1
            logger.info("one commit in %s; nothing was pushed", dest)
            return 0
    except PublishError as exc:
        logger.error("%s", exc)
        return 2
    logger.error("%s", __doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
