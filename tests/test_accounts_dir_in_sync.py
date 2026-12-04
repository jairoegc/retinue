# The gate policy generator spells out the OpenCode accounts folder itself so
# writing the policy never depends on bin/headless_opencode importing. This
# test is the tie between the two copies: if either moves, the guard would
# silently protect the wrong path.

import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "bin"))

import gate_policy
import headless_opencode


def test_gate_and_launcher_agree_on_the_accounts_folder():
    assert gate_policy.OPENCODE_ACCOUNTS_DIR == headless_opencode.DEFAULT_ACCOUNTS_ROOT
