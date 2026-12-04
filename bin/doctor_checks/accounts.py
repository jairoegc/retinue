import json
from pathlib import Path

from claude_cli import CLAUDE_BIN

from .core import GREEN, RED, Context, Result


def login_email(ctx: Context, config_dir: Path) -> str | None:
    """The account a config dir is logged in as; None when logged out/unreadable.

    Team logins report no email, so the plan stands in for it.
    """
    _, out = ctx.run(
        ["env", f"CLAUDE_CONFIG_DIR={config_dir}", str(CLAUDE_BIN), "auth", "status"]
    )
    try:
        status = json.loads(out)
    except ValueError:
        return None
    if not status.get("loggedIn"):
        return None
    return status.get("email") or f"{status.get('subscriptionType', '?')} login"


def check_accounts(ctx: Context) -> list:
    emails = {d: login_email(ctx, d) for d in ctx.loaded.claude_config_dirs()}
    for config_dir, email in emails.items():
        if email is None:
            return [Result(
                "accounts", RED, f"{config_dir} is not logged in (or unreadable)",
                fix=f"CLAUDE_CONFIG_DIR={config_dir} claude auth login",
            )]  # fmt: skip
    by_email: dict = {}
    for config_dir, email in emails.items():
        by_email.setdefault(email, []).append(str(config_dir))
    shared = [dirs for dirs in by_email.values() if len(dirs) > 1]
    if shared:
        return [Result(
            "accounts", RED, f"{' and '.join(shared[0])} are on the same account",
            fix="log one of them into the other account (claude auth login)",
        )]  # fmt: skip
    named = ", ".join(f"{d}: {e}" for d, e in emails.items())
    return [Result("accounts", GREEN, named)]
