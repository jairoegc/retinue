# ----------------------------------------------------------------------------
#  FILE     test_session_guard.py
#  PURPOSE  Session records and which paths an in-process tool may use.
#  PART OF  retinue
# ----------------------------------------------------------------------------
import pytest
import session_guard as guard
import test_session_shell as base
from test_session_shell import SID, record

world = base.world

CHILD = "ses_child1"


def check(world, tool, args, cwd="repos/acme/planning", session=SID):
    request = {
        "action": "check",
        "session": session,
        "tool": tool,
        "input": args,
        "cwd": str(world / cwd),
    }
    return guard.answer(request)


@pytest.fixture
def boxed(world):
    record(world, "repos/acme/planning")
    (world / "repos/acme/planning/link.txt").symlink_to(
        world / "repos/personal/app/theirs.txt"
    )
    return world


def fill(world, value: str) -> str:
    return value.format(w=world, own=world / "scratch" / SID)


@pytest.mark.parametrize(
    "tool, args",
    [
        ("read", {"path": "mine.txt"}),
        ("write", {"path": "new.txt"}),
        ("edit", {"path": "{w}/repos/acme/planning/mine.txt"}),
        ("grep", {"pattern": "x"}),
        ("glob", {"pattern": "**/*.py"}),
        ("write", {"path": "{own}/note"}),
        ("read", {"path": "/usr/share/common-licenses/GPL-3"}),
        ("webfetch", {"url": "https://example.org"}),
    ],
)
def test_the_sessions_own_paths_pass(boxed, tool, args):
    args = {k: fill(boxed, v) for k, v in args.items()}

    assert check(boxed, tool, args) == {"allowed": True, "reason": ""}


@pytest.mark.parametrize(
    "tool, args",
    [
        ("read", {"path": "{w}/repos/personal/app/theirs.txt"}),
        ("read", {"path": "link.txt"}),
        ("read", {"path": "../../personal/app/theirs.txt"}),
        ("write", {"path": "{w}/repos/personal/app/new"}),
        ("write", {"path": "/etc/hosts"}),
        ("grep", {"pattern": "x", "path": "{w}/repos"}),
        ("grep", {"pattern": "x", "path": "{w}"}),
        ("glob", {"pattern": "../../**"}),
        ("glob", {"pattern": "{w}/repos/personal/**"}),
        ("read", {"path": ".env"}),
        ("write", {"path": "key.pem"}),
        ("write", {"path": "opencode.json"}),
        ("edit", {"path": ".opencode/opencode.jsonc"}),
        ("read", {"path": "/tmp/somebody-elses"}),
        ("patch", {"patchText": "*** Add File: {w}/repos/personal/app/x\n+1"}),
        ("opencode_session_move", {"directory": "{w}/repos/personal/app"}),
        ("generate_image", {"prompt": "p", "images": ["{w}/repos/personal/app/a.png"]}),
    ],
)
def test_everything_else_is_refused(boxed, tool, args):
    args = {
        k: [fill(boxed, x) for x in v] if isinstance(v, list) else fill(boxed, v)
        for k, v in args.items()
    }

    assert check(boxed, tool, args)["allowed"] is False


def test_a_moved_session_is_still_judged_by_its_first_folder(boxed):
    answer = check(boxed, "read", {"path": "theirs.txt"}, cwd="repos/personal/app")

    assert answer["allowed"] is False


def test_an_unknown_session_is_refused(boxed):
    assert not check(boxed, "read", {"path": "mine.txt"}, session="ses_no")["allowed"]


def test_an_org_not_in_the_list_is_not_checked(world):
    record(world, "repos/personal/app")

    assert check(world, "read", {"path": "/etc/hosts"})["allowed"]


def test_a_record_is_written_once_and_a_child_takes_its_parents(world):
    ask = {"action": "record", "session": SID}
    guard.answer({**ask, "folder": str(world / "repos/acme/planning")})
    guard.answer({**ask, "folder": str(world / "repos/personal/app")})
    guard.answer(
        {
            "action": "record",
            "session": CHILD,
            "parent": SID,
            "folder": str(world / "repos/personal/app"),
        }
    )

    loaded = guard.instance.current()
    for session in (SID, CHILD):
        folder = guard.session_shell.session_folder(loaded, session)
        assert folder == world / "repos/acme/planning"
