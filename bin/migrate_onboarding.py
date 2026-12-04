#!/usr/bin/env python3
# ----------------------------------------------------------------------------
#  FILE     migrate_onboarding.py
#  PURPOSE  Rewrite the instance's old `lifecycle` org records as `onboarding`.
#  PART OF  retinue
#  CREATED  2026-11-21
# ----------------------------------------------------------------------------
#  WHY      `orgs.<org>.lifecycle: {context_repo, onboarding}` became
#           `orgs.<org>.onboarding: {skill, source}` ("none" stays "none").
#           Readers refuse the old shape and name this command.
#  READ     Dry run by default: prints the plan, writes nothing. `--apply`
#           writes instance.json; `--reverse` plans or applies the way back.
# ----------------------------------------------------------------------------
"""Migrate org lifecycle records to onboarding records.

Usage:
    python3 bin/migrate_onboarding.py [--apply] [--reverse]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import onboarding
from runtime import INSTANCE_HOME


def run(home: Path, apply: bool, reverse: bool) -> list:
    path = home / "instance.json"
    data = json.loads(path.read_text())
    changed = onboarding.migrate(data, reverse=reverse)
    if apply and changed:
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return changed


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(prog="migrate_onboarding.py")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args(argv)
    changed = run(INSTANCE_HOME, args.apply, args.reverse)
    for line in changed:
        sys.stdout.write(line + "\n")
    if not changed:
        sys.stdout.write("nothing to migrate\n")
    elif not args.apply:
        sys.stdout.write("dry run: nothing written; add --apply\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
