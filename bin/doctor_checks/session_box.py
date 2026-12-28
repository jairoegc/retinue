"""Doctor area `session-box`: is the box on, and does it hold (est-11 3.1)?

For each org in `services.gate.session_sandbox`: one boxed command that must
work, one that must not, and the read-only token its repos need.
"""

import stat
import subprocess
from pathlib import Path

import box_token
import sandbox
import session_shell

from .core import AMBER, GREEN, RED, Context, Result

AREA = "session-box"
TIMEOUT_SECONDS = 30


def probe_script(folder: Path, outside: list) -> str:
    """Exit 0 only when the folder is readable and nothing outside is."""
    lines = [f"ls '{folder}' >/dev/null || exit 2"]
    lines += [f"ls '{path}' >/dev/null 2>&1 && exit 3" for path in outside]
    return "\n".join([*lines, "exit 0"])


def canary(loaded, org: str) -> str | None:
    """None when the box holds for the org, else what went wrong."""
    root = loaded.repo_root().resolve()
    folders = sorted(p for p in (root / org).glob("*") if p.is_dir())
    if not folders:
        return None
    box = session_shell.plan(loaded, folders[0], folders[0], scan=False)
    if box is None:
        return "its folder is not boxed"
    shared = [*box.visible, *box.writable]
    outside = [
        root / other
        for other in loaded.data["orgs"]
        if other != org
        and (root / other).is_dir()
        and not any(root / other in p.parents for p in shared)
    ]
    # A live door: the user's runtime folder, gone inside a box.
    outside += [p for p in Path("/run/user").glob("*") if p.is_dir()]
    done = subprocess.run(
        [
            *sandbox.session_argv(box),
            "/bin/bash",
            "-c",
            probe_script(folders[0], outside),
        ],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    if done.returncode == 0:
        return None
    if done.returncode == 3:
        return "a boxed command reached something outside its org"
    return f"a boxed command failed: {done.stderr.strip()[:200]}"


def token_result(loaded, org: str) -> Result | None:
    if not box_token.github_repos(loaded.repo_root() / org):
        return None
    path = box_token.token_path(org)
    if not box_token.read_token(path):
        return Result(
            AREA, AMBER, f"{org}: no read-only token; boxed sessions cannot fetch",
            fix=f"python3 bin/box_token.py set {org}",
        )  # fmt: skip
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        return Result(
            AREA, RED, f"{org}: the token file is readable by others",
            fix=f"chmod 600 {path}",
        )  # fmt: skip
    return None


def check_session_box(ctx: Context) -> list:
    loaded = ctx.loaded
    try:
        orgs = session_shell.boxed_orgs(loaded)
    except session_shell.Refused as exc:
        return [Result(AREA, RED, str(exc))]
    if not orgs:
        return [Result(AREA, GREEN, "off: no org in services.gate.session_sandbox")]
    reason = sandbox.available()
    if reason:
        return [Result(AREA, RED, f"on, and {reason}: the server will not start")]
    results = []
    for org in orgs:
        if org not in loaded.data["orgs"]:
            results.append(Result(AREA, RED, f"{org}: not an org of this instance"))
            continue
        try:
            wrong = canary(loaded, org)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            wrong = f"the box could not be built: {exc}"
        results.append(
            Result(AREA, RED, f"{org}: {wrong}")
            if wrong
            else Result(AREA, GREEN, f"{org}: boxed, and it holds")
        )
        results += filter(None, [token_result(loaded, org)])
    return results
