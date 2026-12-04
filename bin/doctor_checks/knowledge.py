import os

from .core import AMBER, GREEN, RED, Context, Result


def check_knowledge(ctx: Context) -> list:
    # Git Markdown is the wiki: a project with no readable root cannot be
    # searched, and a proposal folder inside a root would be published.
    loaded = ctx.loaded
    results = []
    for project in loaded.knowledge_projects():
        for root in loaded.knowledge_roots(project):
            if not root.is_dir():
                results.append(Result(
                    "knowledge", AMBER, f"{project}: {root} is missing",
                    fix=f"create it, or fix orgs.{project}.knowledge in instance.json",
                ))  # fmt: skip
            elif not os.access(root, os.R_OK | os.X_OK):
                results.append(Result(
                    "knowledge", RED, f"{project}: {root} is not readable",
                    fix=f"chmod is the operator's call: {root}",
                ))  # fmt: skip
    folder = loaded.knowledge_proposals()
    if folder.exists() and not os.access(folder, os.W_OK):
        results.append(Result(
            "knowledge", RED, f"proposals folder {folder} is not writable",
            fix="fix its mode; agents can only propose drafts there",
        ))  # fmt: skip
    return results or [
        Result(
            "knowledge",
            GREEN,
            f"{len(loaded.knowledge_projects())} projects, proposals in {folder.name}",
        )
    ]
