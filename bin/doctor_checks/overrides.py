# ----------------------------------------------------------------------------
#  FILE     overrides.py
#  PURPOSE  Doctor area `overrides`: each declared override still shadows something.
#  PART OF  retinue
#  CREATED  2026-11-30
# ----------------------------------------------------------------------------
#  WHY      An override lets the instance shadow an engine role or skill on
#           purpose. One left behind after the engine drops the name would
#           hide the next real clash. Packs, which used to share this area,
#           are retired (dissolve-packs); the instance area reports a
#           `packs` key, since the instance then fails to load.
#  READ     Reads instance.json itself, not the loaded instance, so it runs
#           even when the instance doesn't load.
# ----------------------------------------------------------------------------

from pathlib import Path

import instance

import roles

from .core import AMBER, GREEN, RED, Context, Result, read_json


def _offers(base: Path, kind: str) -> set:
    marker = "role.json" if kind == "role" else "SKILL.md"
    return set(roles.offered(base, f"{kind}s", marker))


def check_overrides(ctx: Context) -> list:
    if ctx.home is None:
        return []  # no pointer: the instance area says so
    data = read_json(ctx.home / "instance.json", None)
    if not isinstance(data, dict):
        return []  # unreadable instance.json: the instance area says so
    overrides = data.get("overrides", [])
    if not isinstance(overrides, list):
        return [Result("overrides", RED, "overrides must be a list",
                       fix="fix instance.json")]  # fmt: skip
    results = []
    for entry in overrides:
        kind, _, name = str(entry).partition(":")
        if kind not in instance.OVERRIDE_KINDS:
            continue  # the instance area reports a malformed entry
        bases = [ctx.home, instance.ENGINE_HOME]
        if sum(name in _offers(base, kind) for base in bases) < 2:
            results.append(Result(
                "overrides", AMBER, f"override {entry} shadows nothing",
                fix=f"remove `{entry}` from `overrides` in instance.json",
                fix_safe=False,
            ))  # fmt: skip
    if results:
        return results
    return [Result("overrides", GREEN, f"{len(overrides)} overrides, each in use")]
