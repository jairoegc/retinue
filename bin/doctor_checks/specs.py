import re

from .core import GREEN, RED, Context, Result, agents


def persona_names(ctx: Context) -> dict:
    """Persona name -> the role id to write instead, for every name to avoid."""
    import cast  # imports instance only; kept lazy like the cast check

    names = {}
    role_ids = {role.lower() for role in ctx.loaded.catalog}
    persona_roles = {
        a["role"]: a for a in agents(ctx).values()
        if a.get("role") and ctx.loaded.role_flag(a, "persona")
    }  # fmt: skip
    for role, a in persona_roles.items():
        if a.get("persona"):
            names.setdefault(a["persona"], role)
    folder = cast.cast_dir(ctx.loaded)
    if folder is not None and folder.is_dir():
        for role in persona_roles:
            try:
                names.setdefault(cast.load_card(folder, role).name, role)
            except cast.CastError:
                pass  # the cast check reports an unreadable card
    return {name: role for name, role in names.items() if name.lower() not in role_ids}


def check_specs(ctx: Context) -> list:
    folder = ctx.home / "openspec" / "specs"
    files = sorted(folder.glob("*/spec.md")) if folder.is_dir() else []
    names = persona_names(ctx)
    if not files:
        return [Result("specs", GREEN, "no main specs")]
    if not names:
        return [
            Result("specs", GREEN, f"{len(files)} specs; no persona names to check")
        ]
    patterns = {
        name: re.compile(rf"\b{re.escape(name)}\b", re.IGNORECASE) for name in names
    }
    results = []
    for path in files:
        for number, line in enumerate(path.read_text().splitlines(), start=1):
            for name, pattern in patterns.items():
                if pattern.search(line):
                    role = names[name]
                    results.append(Result(
                        "specs", RED,
                        f"{path.relative_to(ctx.home)}:{number} names persona "
                        f"{name!r}: say the role {role!r} instead",
                        fix=f"replace {name!r} with the role {role!r} in {path.name}",
                    ))  # fmt: skip
    return results or [Result("specs", GREEN, f"{len(files)} specs; no persona names")]
