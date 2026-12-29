import getpass

import front_end
import oc_service

from .core import AMBER, GREEN, RED, Context, Result

USER = getpass.getuser()
RC_PREFIX = "claude-rc-"


def check_phone(ctx: Context) -> list:
    # The phone reaches the agents through the OpenCode server only. The
    # opencode area owns the server's fix; this one says what the phone sees.
    results = []
    unit = oc_service.UNIT_NAME
    managed = ctx.loaded is not None and front_end.managed(ctx.loaded.data)
    _, state = (
        ("", "") if managed else ctx.run(["systemctl", "--user", "is-active", unit])
    )
    if managed:
        results.append(
            Result("phone", GREEN, "the phone reaches it through the front-end")
        )
    elif state == "active":
        results.append(Result("phone", GREEN, f"{unit} active: the phone reaches it"))
    else:
        results.append(Result(
            "phone", RED,
            f"{unit} is {state or 'not running'}: the phone reaches nothing",
            fix="see the opencode area",
        ))  # fmt: skip
    # A Remote Control unit left enabled starts a second, ungoverned way in
    # at the next logon.
    _, listing = ctx.run(["systemctl", "--user", "list-unit-files", RC_PREFIX + "*"])
    for line in listing.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].startswith(RC_PREFIX) and parts[1] == "enabled":
            results.append(Result(
                "phone", RED, f"{parts[0]} still enabled after the cutover",
                fix=f"systemctl --user disable --now {parts[0]}",
            ))  # fmt: skip
    _, linger = ctx.run(["loginctl", "show-user", USER, "--property=Linger"])
    if linger.strip() == "Linger=yes":
        results.append(Result("phone", GREEN, "lingering on"))
    else:
        results.append(Result(
            "phone", AMBER, "lingering off: units stop at logout",
            fix=f"loginctl enable-linger {USER}",
        ))  # fmt: skip
    return results
