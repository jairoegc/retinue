"""Doctor area `notify`: can the engine reach the operator (self-notify D7)?

Checks the instance's `notify` key, the secrets file's mode (never its
contents) and the recent attempts. A disabled channel is never reported.
GOTCHA: Home Assistant reachability is not probed: a doctor run would need
the network and the webhook's base, and a failed test or send already shows
up here as three failed attempts.
"""

import notify

from .core import AMBER, GREEN, RED, Context, Result, state_root

AREA = "notify"
FAILED_STREAK = 3


def failing_channels(records: list, enabled: list) -> list:
    """Enabled channels whose last three delivery attempts all failed."""
    failing = []
    for channel in enabled:
        tried = [
            r.get("outcome")
            for r in records
            if r.get("channel") == channel and r.get("outcome") in ("sent", "failed")
        ]
        last = tried[-FAILED_STREAK:]
        if len(last) == FAILED_STREAK and all(o == "failed" for o in last):
            failing.append(channel)
    return failing


def check_notify(ctx: Context) -> list:
    try:
        settings = notify.read_settings(ctx.loaded.data)
    except notify.NotifyError as exc:
        return [Result(AREA, RED, f"instance.json: {exc}", fix="fix the notify key")]
    enabled = list(settings.enabled())
    if not enabled:
        return [
            Result(
                AREA,
                AMBER,
                "no notification channel configured: nothing reaches the operator",
                fix="add a channel under notify.channels in instance.json, "
                "then run notify.py test <channel>",
            )
        ]
    results = []
    path = notify.secrets_path()
    problem = notify.secrets_problem(path)
    if problem:
        results.append(Result(AREA, RED, problem, fix=f"chmod 0600 {path}"))
    elif not path.exists():
        results.append(
            Result(
                AREA,
                AMBER,
                f"{path} missing: channels that need a token or password fail",
                fix=f"write {path} by hand, mode 0600",
            )
        )
    records = notify.read_attempts(state_root(ctx) / notify.ATTEMPTS)
    for channel in failing_channels(records, enabled):
        results.append(
            Result(
                AREA,
                RED,
                f"{channel}: the last {FAILED_STREAK} attempts failed",
                fix=f"python3 bin/notify.py status; then notify.py test {channel}",
            )
        )
    if not results:
        results.append(Result(AREA, GREEN, f"channels enabled: {', '.join(enabled)}"))
    return results
