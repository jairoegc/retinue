"""Where runtime state lives, and what the move left behind (state_paths)."""

import state_paths

from .core import AMBER, GREEN, Context, Result

STATUS_FIX = "python3 bin/migrate_state.py status"
# Files that only keep an empty folder in git.
PLACEHOLDERS = {".gitkeep", ".keep", ".gitignore"}


def leftover_files(ctx: Context) -> list:
    root = state_paths.old_root(ctx.home)
    if not root.is_dir():
        return []
    return sorted(
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file() and p.name not in PLACEHOLDERS
    )


def check_state(ctx: Context) -> list:
    if not state_paths.moved(ctx.state_dir):
        return [Result(
            "state", GREEN,
            f"runtime state in {state_paths.old_root(ctx.home)} (not moved; "
            "python3 bin/migrate_state.py plan shows the move)",
        )]  # fmt: skip
    old = state_paths.old_root(ctx.home)
    results = [
        Result(
            "state",
            AMBER,
            f"state file left in the instance after the move: {old / rel}",
            fix=STATUS_FIX,
        )
        for rel in leftover_files(ctx)
    ]
    return results or [
        Result("state", GREEN, f"runtime state moved to {ctx.state_dir}; none left")
    ]
