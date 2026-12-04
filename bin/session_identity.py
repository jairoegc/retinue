#!/usr/bin/env python3
# ----------------------------------------------------------------------------
#  FILE     session_identity.py
#  PURPOSE  Keep what provider and model each session actually runs on.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  WHY      The server's session list carries cost but no model, so a session
#           opened by hand could not be priced. The gate's context hook sees
#           the model on every call; this is where that observation lands.
#  READ     One entry per session: provider, model, when, and the models it
#           used before. Written by the gate after an allowed call, read by the
#           spend recorder. No price and no cost ever appears here.
#  GOTCHA   One owner. Only the gate writes it; the recorder only reads. A
#           model switch keeps the old entry in `history`, so a delta already
#           booked under the old provider is not retroactively wrong.
# ----------------------------------------------------------------------------
"""Session -> provider and model observations."""

import argparse
import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

import product

logger = logging.getLogger("session_identity")

STATE_FILE = product.state_dir() / "session-identity.json"
FILE_MODE = 0o600


# --[ 1. file ]----------------------------------------------------------------


def read(path: Path = STATE_FILE) -> dict:
    """Session id -> entry. An unreadable file is empty, never an error."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text())
    except ValueError:
        logger.warning("%s is unreadable; ignoring it", path)
        return {}
    sessions = data.get("sessions") if isinstance(data, dict) else None
    return sessions if isinstance(sessions, dict) else {}


def write(path: Path, sessions: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"sessions": sessions}, indent=2, sort_keys=True) + "\n")
    os.chmod(path, FILE_MODE)


# --[ 2. one observation ]-----------------------------------------------------


def note(
    session: str, provider: str, model: str, now: datetime, path: Path = STATE_FILE
) -> bool:
    """Record what a session runs on. True when something changed.

    Idempotent for the same provider and model: a session that makes a hundred
    calls writes one line.
    """
    if not session or not provider or not model:
        return False
    sessions = read(path)
    previous = sessions.get(session) or {}
    if previous.get("provider") == provider and previous.get("model") == model:
        return False
    history = list(previous.get("history") or [])
    if previous.get("provider") and previous.get("model"):
        history.append({"provider": previous["provider"], "model": previous["model"]})
    sessions[session] = {
        "provider": provider,
        "model": model,
        "at": now.isoformat(),
        "history": history,
    }
    write(path, sessions)
    return True


def provider_and_model(session: str, path: Path = STATE_FILE) -> tuple[str, str]:
    entry = read(path).get(session) or {}
    return str(entry.get("provider") or ""), str(entry.get("model") or "")


# --[ 3. main ]----------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    p_note = sub.add_parser("note")
    p_note.add_argument("session")
    p_note.add_argument("--provider", required=True)
    p_note.add_argument("--model", required=True)
    p_note.add_argument("--path", type=Path, default=STATE_FILE)
    p_show = sub.add_parser("show")
    p_show.add_argument("--path", type=Path, default=STATE_FILE)
    args = parser.parse_args(argv)

    if args.action == "note":
        changed = note(
            args.session, args.provider, args.model, datetime.now(), args.path
        )
        sys.stdout.write(("noted" if changed else "unchanged") + "\n")
        return 0
    for session, entry in sorted(read(args.path).items()):
        sys.stdout.write(f"{session}  {entry.get('provider')}  {entry.get('model')}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
