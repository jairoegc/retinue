import re

from .core import GREEN, RED, Context, Result

PROVIDER_VARS = ("ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")


def check_env(ctx: Context) -> list:
    _, env = ctx.run(["systemctl", "--user", "show-environment"])
    present = [v for v in PROVIDER_VARS if re.search(rf"^{v}=", env, re.MULTILINE)]
    if present:
        return [Result(
            "env", RED, f"{', '.join(present)} set for systemd user units",
            fix=" && ".join(f"systemctl --user unset-environment {v}" for v in present),
        )]  # fmt: skip
    return [Result("env", GREEN, "no provider variables in the systemd env")]
