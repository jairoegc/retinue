# ----------------------------------------------------------------------------
#  FILE     session_guard.py
#  PURPOSE  What the plugin asks: record a session, may this tool use a path.
#  PART OF  retinue
#  CREATED  2026-12-28
# ----------------------------------------------------------------------------
#  WHY      File tools run inside the OpenCode process, where no box reaches
#           them (est-11 D3). The same plan that boxes a session's shell
#           decides their paths, so the two cannot drift apart.
#  READ     One JSON object on stdin, one on stdout:
#             {"action": "record", "session", "folder", "parent"?}
#             {"action": "check", "session", "tool", "input", "cwd"}
#  GOTCHA   A record is written once: a moved session keeps its first folder.
# ----------------------------------------------------------------------------
"""Session records and the path check for in-process tools."""

import json
import os
import re
import sys
from pathlib import Path

import gate_policy
import grants
import instance
import product
import sandbox
import session_shell

# Tool name -> (how its paths are used, the input fields that carry one).
TOOLS = {
    "read": ("read", ("path",)),
    "glob": ("search", ("path",)),
    "grep": ("search", ("path",)),
    "edit": ("write", ("path",)),
    "write": ("write", ("path",)),
    "patch": ("write", ()),
    "apply_patch": ("write", ()),
    "generate_image": ("write", ("path", "images")),
    "generate_video": ("write", ("path", "start", "end", "references")),
    "browser_tabs_open": ("read", ("path",)),
    "opencode_session_move": ("enter", ("directory",)),
    "opencode_session_create": ("enter", ("directory",)),
}
PATCH_FILE_RE = re.compile(
    r"^\*\*\* (?:Add|Update|Delete) File: (.+)$|^\*\*\* Move to: (.+)$", re.MULTILINE
)
WILDCARD_RE = re.compile(r"[*?\[{]")
# Where OpenCode leaves a long tool output for the session to read back.
OUTPUT_DIRS = ("shell", "tool-output")


def record(loaded, session_id: str, folder: str, parent: str | None = None) -> None:
    """Write the session's folder once; a child takes its parent's."""
    if not session_shell.SESSION_ID_RE.match(session_id):
        raise session_shell.Refused("not a session id")
    path = session_shell.record_path(loaded, session_id)
    if path.exists():
        return
    if parent:
        folder = str(session_shell.session_folder(loaded, parent))
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    partial = path.with_suffix(f".{os.getpid()}")
    partial.write_text(json.dumps({"folder": str(Path(folder).resolve())}))
    partial.replace(path)


def output_dirs() -> list:
    account = gate_policy.OPENCODE_ACCOUNTS_DIR / f"server-{product.NAME}"
    return [account / "data" / "opencode" / name for name in OUTPUT_DIRS]


def paths_of(tool: str, args: dict) -> list:
    """The path strings a tool call names; a glob's pattern included."""
    _, fields = TOOLS[tool]
    found = []
    for field in fields:
        value = args.get(field)
        found += value if isinstance(value, list) else [value]
    if tool in ("patch", "apply_patch"):
        text = args.get("patchText") or args.get("patch") or ""
        found += [a or b for a, b in PATCH_FILE_RE.findall(str(text))]
    return [p for p in found if isinstance(p, str) and p and "://" not in p]


def _resolve(text: str, cwd: Path) -> Path:
    path = Path(text).expanduser()
    return (path if path.is_absolute() else cwd / path).resolve()


def _inside_any(path: Path, folders) -> bool:
    return any(path == f or f in path.parents for f in folders)


def refusal(box: sandbox.SessionBox, use: str, path: Path) -> str | None:
    """Why `path` may not be used this way (read, search, write, enter)."""
    if use == "enter":
        inside = _inside_any(path, (*box.visible, *box.writable))
        return None if inside else "a session stays in its own org"
    if use == "write" and set(path.parts) & set(sandbox.REPO_CONFIG):
        return "a repo's OpenCode config is the operator's to edit"
    if _inside_any(path, box.writable) or (box.tmp and _inside_any(path, [box.tmp])):
        hidden = path.is_file() and path in box.hidden_files
        secret = hidden or sandbox.SECRET_FILE_RE.match(path.name)
        return "it is a secret file" if secret else None
    if use == "write":
        return "it is outside this session's writable folders"
    if sandbox.SECRET_FILE_RE.match(path.name) or path in box.hidden_files:
        return "it is a secret file"
    if use == "read" and _inside_any(path, output_dirs()):
        return None
    if _inside_any(path, box.visible):
        return None
    if _inside_any(path, box.hidden_dirs):
        return "it is hidden from sessions"
    if path == box.repo_root or box.repo_root in path.parents:
        return "it belongs to another org"
    temp = Path("/tmp").resolve()
    if path == temp or temp in path.parents:
        return f"temporary files of this session live in {box.tmp}"
    if use == "search":
        closed = (box.repo_root, *box.hidden_dirs)
        if any(path in c.parents for c in closed):
            return "that folder contains other orgs or hidden stores"
    return None


def check(loaded, session_id: str, tool: str, args: dict, cwd: str) -> str | None:
    """None when the call may run, else why not.

    Raises:
        session_shell.Refused: the session cannot be told apart.
    """
    if tool not in TOOLS or not session_shell.boxed_orgs(loaded):
        return None
    folder = session_shell.session_folder(loaded, session_id)
    here = Path(cwd or folder).resolve()
    box = session_shell.plan(loaded, folder, here, session_id, scan=False)
    if box is None:
        return None
    use, _ = TOOLS[tool]
    texts = paths_of(tool, args)
    if use == "search":
        pattern = str(args.get("pattern") or "") if tool == "glob" else ""
        if ".." in Path(pattern).parts:
            return "a glob pattern may not climb with `..`"
        if pattern.startswith(("/", "~")):
            texts.append(WILDCARD_RE.split(pattern)[0])
        texts = texts or [str(here)]
    for text in texts:
        path = _resolve(text, here)
        reason = refusal(box, use, path)
        if reason:
            return f"{path}: {reason}. Stay inside {folder}."
    return None


def answer(request: dict) -> dict:
    try:
        loaded = instance.current()
        session = str(request.get("session") or "")
        if request.get("action") == "record":
            if session_shell.boxed_orgs(loaded):
                record(loaded, session, request["folder"], request.get("parent"))
            return {"allowed": True, "reason": ""}
        reason = check(
            loaded,
            session,
            str(request.get("tool") or ""),
            request.get("input") or {},
            str(request.get("cwd") or ""),
        )
    except (
        session_shell.Refused,
        instance.InstanceError,
        grants.GrantError,
        ValueError,
        OSError,
        KeyError,
    ) as exc:
        reason = str(exc)
    return {"allowed": reason is None, "reason": reason or ""}


def main() -> int:
    try:
        request = json.loads(sys.stdin.read())
    except ValueError:
        request = None
    if not isinstance(request, dict):
        print(json.dumps({"allowed": False, "reason": "unreadable request"}))
        return 0
    print(json.dumps(answer(request)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
