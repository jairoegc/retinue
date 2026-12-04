from .core import GREEN, RED, Context, Result, agents


def check_cast(ctx: Context) -> list:
    import cast  # imports instance only; kept lazy like the gate's contract

    folder = cast.cast_dir(ctx.loaded)
    if folder is None:
        return [Result("cast", GREEN, "no cast")]
    if not folder.is_dir():
        return [Result(
            "cast", RED, f"cast folder {folder} doesn't exist",
            fix="clone the cast repo there, or fix `cast` in instance.json",
        )]  # fmt: skip

    results = []
    roles = sorted({
        a.get("role") for a in agents(ctx).values()
        if a.get("role") and ctx.loaded.role_flag(a, "persona")
    })  # fmt: skip
    for role in roles:
        try:
            cast.load_card(folder, role)
        except cast.CastError as exc:
            results.append(Result(
                "cast", RED, str(exc), fix=f"add or fix {folder / (role + '.md')}"
            ))  # fmt: skip

    if not any(r.status == RED for r in results):
        results.insert(
            0, Result("cast", GREEN, f"cast {folder.name}: {len(roles)} cards")
        )
    return results
