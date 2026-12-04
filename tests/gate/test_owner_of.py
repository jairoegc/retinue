# guard_state_owners: a folder key owns the monthly files under it.

import sys

from gate_helpers import HOOKS_DIR

sys.path.insert(0, str(HOOKS_DIR))
from guard_state_owners import owner_of

FILES = {
    "opencode-ledger": "gate@agents",
    "delegations": "planner@x",
    "spawned.json": "chief@p",
}


def test_a_monthly_file_is_owned_by_its_folder_key():
    assert owner_of("opencode-ledger/2026-11.jsonl", FILES) == "gate@agents"
    assert owner_of("delegations/2026-12.jsonl", FILES) == "planner@x"


def test_a_file_with_its_own_entry_keeps_that_owner():
    assert owner_of("spawned.json", FILES) == "chief@p"


def test_a_name_that_only_starts_with_a_folder_key_is_unowned():
    assert owner_of("opencode-ledger.jsonl", FILES) is None
    assert owner_of("delegations-old/2026-11.jsonl", FILES) is None


def test_the_longest_folder_above_the_file_decides():
    files = {"shared": "a", "shared/sub": "b"}
    assert owner_of("shared/sub/x.jsonl", files) == "b"
