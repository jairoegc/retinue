# ----------------------------------------------------------------------------
#  FILE     tracker_link.py
#  PURPOSE  Draft the attachment that points a tracker issue back to a task.
#  PART OF  retinue
# ----------------------------------------------------------------------------
#  READ     Prints a draft; never calls the tracker. Creating the attachment is
#           an external write the operator approves (task-tracker D4).
#  GOTCHA   The URL is the identity; the planner checks for it before writing,
#           dedup is not guaranteed; the same task and issue give the same draft.
# ----------------------------------------------------------------------------
"""Draft the issue-side link of a task (task-tracker D4).

Usage:
    python3 bin/tracker_link.py <org> <task-id> <issue> "<task title>"

Prints the draft as JSON: the issue key to store as the task's `tracker_item`
and the attachment (URL and title) to create on the issue.
"""

import json
import re
import sys

ORG = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
TASK = re.compile(r"^(?:task-)?(\d+)$")
ISSUE = re.compile(r"^[A-Za-z0-9][\w.#/-]{0,79}$")  # mailbox.TRACKER_ITEM
TITLE_MAX = 200


class LinkError(Exception):
    """The org, task or issue is malformed."""


def attachment_url(org: str, task: str) -> str:
    """`retinue://<org>/task-N`, the attachment's identity.

    Raises:
        LinkError: a malformed org or task id.
    """
    if not ORG.match(org):
        raise LinkError(f"bad org {org!r}: lowercase letters, digits and dashes")
    found = TASK.match(task)
    if not found:
        raise LinkError(f"bad task id {task!r}: use task-N or N")
    return f"retinue://{org}/task-{int(found.group(1))}"


def draft(org: str, task: str, issue: str, title: str) -> dict:
    """The link draft for one task and one issue.

    Raises:
        LinkError: malformed input, or an empty title.
    """
    if not ISSUE.match(issue):
        raise LinkError(f"bad issue {issue!r}: use a key like OPS-12")
    title = " ".join(title.split())[:TITLE_MAX]
    if not title:
        raise LinkError("the task title is empty")
    return {
        "tracker_item": issue,
        "attachment": {
            "issue": issue,
            "url": attachment_url(org, task),
            "title": title,
        },
        "note": "external write: show the operator, wait for approve <id>",
    }


def main(argv: list | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        print(json.dumps(draft(*args), indent=2))
    except LinkError as exc:
        print(f"tracker_link: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
