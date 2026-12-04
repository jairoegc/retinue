# ----------------------------------------------------------------------------
#  FILE     claude_cli.py
#  PURPOSE  Absolute path to the claude binary, defined once.
#  PART OF  retinue
#  CREATED  2026-11-09
# ----------------------------------------------------------------------------
#  WHY      One place names the claude binary, so a harness change edits one
#           line.
#  GOTCHA   Importers keep the name CLAUDE_BIN; tests patch
#           <module>.CLAUDE_BIN.
# ----------------------------------------------------------------------------

from pathlib import Path

CLAUDE_BIN = Path.home() / ".local/bin/claude"
