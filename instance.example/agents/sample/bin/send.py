"""Show or send the list (sample agent repo)."""

import sys
from pathlib import Path

LIST = Path(__file__).resolve().parent.parent / "data/list.md"


def main(argv: list) -> int:
    command = argv[0] if argv else "show"
    text = LIST.read_text() if LIST.is_file() else "(empty)\n"
    if command == "show":
        print(text, end="")
        return 0
    if command == "send":
        print("would send:\n" + text, end="")
        return 0
    print(f"unknown command {command!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
