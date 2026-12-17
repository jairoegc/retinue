# ----------------------------------------------------------------------------
#  FILE     gate_pin.py
#  PURPOSE  The gate version this engine pins, and how the checkout compares.
#  PART OF  retinue
#  CREATED  2026-11-29
# ----------------------------------------------------------------------------
#  WHY      gate-standalone D6 / 1.2: the gate is its own repo; the engine
#           pins one version of it and doctor reports a mismatch.
#  READ     `gate.pin.json` beside this engine: version and commit. The
#           checkout is $RETINUE_GATE_DIR, else `retinue-gate` next to the
#           engine. The answers: is it there, is it at the pin, has its
#           working tree uncommitted changes (the live guards run from it,
#           so a half-done edit runs too), and does
#           the engine's own gate/ (still the one that runs until the
#           cutover, tasks 6.x) equal the pinned gate/.
#  GOTCHA   Read-only: git ls-tree / hash-object never write.
# ----------------------------------------------------------------------------
"""The engine's pin on the gate.

Usage:
    python3 bin/gate_pin.py show          # the pin and how the checkout compares
    python3 bin/gate_pin.py set           # pin the checkout's HEAD (must be tagged)
"""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import release

ENGINE_DIR = Path(__file__).resolve().parent.parent
PIN_FILE = ENGINE_DIR / "gate.pin.json"
GATE_DIR_ENV = "RETINUE_GATE_DIR"
# Engine files under gate/ the gate repo doesn't carry: plugin tests that
# need the engine's policy generator.
SKIP_DIRS = {"__pycache__", "node_modules", ".pytest_cache"}
ENGINE_ONLY = {
    "gate/opencode/cover.test.ts",
    "gate/opencode/unknown_tools.test.ts",
}

Run = Callable[[list], tuple]


def _run(cmd: list) -> tuple:
    try:
        done = subprocess.run(
            cmd, check=False, capture_output=True, text=True, timeout=30
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    return done.returncode, done.stdout


def gate_dir(
    environ=os.environ, engine_dir: Path = ENGINE_DIR, release_file: Path | None = None
) -> Path:
    """The gate repo or install: $RETINUE_GATE_DIR, else the one release.json
    adopts (its `dev` checkout or `<opt>/gate/current`), else the folder
    beside the engine. A malformed release.json falls through to the last;
    the doctor reports it."""
    override = environ.get(GATE_DIR_ENV)
    if override:
        return Path(override).expanduser()
    try:
        adopted = release.product_dir("gate", release.read(release_file))
    except release.ReleaseError:
        adopted = None
    return adopted or engine_dir.parent / release.PRODUCTS["gate"]


def live_gate_dir(environ=os.environ, engine_dir: Path = ENGINE_DIR) -> Path:
    """The gate/ that runs: the checkout's (gate-standalone 6.2), else the
    engine's own copy, kept for rollback. Doctor says which."""
    checkout = gate_dir(environ, engine_dir) / "gate"
    return checkout if (checkout / "common.py").exists() else engine_dir / "gate"


def read_pin(path: Path = PIN_FILE) -> dict | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    ok = isinstance(data, dict) and all(
        isinstance(data.get(k), str) for k in ("version", "commit")
    )
    return data if ok else None


def is_install(folder: Path) -> bool:
    """An installed copy (`git archive` of a tag): no .git, file or folder."""
    return not (Path(folder) / ".git").exists()


def _files(folder: Path) -> list:
    """Files under folder/gate as repo paths, skipping build leftovers."""
    root = Path(folder)
    return sorted(
        str(p.relative_to(root))
        for p in (root / "gate").rglob("*")
        if p.is_file() and not set(p.relative_to(root).parts) & SKIP_DIRS
    )


def tracked(engine_dir: Path, run: Run = _run) -> list:
    """The engine's tracked files under gate/, as repo paths. An installed
    engine has no git: every file it carries is tracked."""
    if is_install(engine_dir):
        return _files(engine_dir)
    code, out = run(["git", "-C", str(engine_dir), "ls-files", "gate"])
    return sorted(out.split()) if code == 0 else []


def install_drift(engine_dir: Path, install: Path, run: Run = _run) -> list:
    """Paths where the engine's gate/ differs from an installed gate's, by
    bytes: the install is the pinned tag's tree, so no git is needed."""
    theirs = set(_files(install))
    ours = {p for p in tracked(engine_dir, run) if p not in ENGINE_ONLY}
    differ = theirs ^ ours
    for path in theirs & ours:
        if (engine_dir / path).read_bytes() != (install / path).read_bytes():
            differ.add(path)
    return sorted(differ)


def runs_bundled(environ=os.environ, engine_dir: Path = ENGINE_DIR) -> bool:
    """True when no gate is found and the engine's own older gate/ runs."""
    return live_gate_dir(environ, engine_dir) != gate_dir(environ, engine_dir) / "gate"


def drift(engine_dir: Path, checkout: Path, commit: str, run: Run = _run) -> list:
    """Paths where the engine's gate/ differs from the pinned commit's."""
    code, out = run(["git", "-C", str(checkout), "ls-tree", "-r", commit, "gate"])
    if code != 0:
        return ["(the pinned commit is not in the checkout)"]
    pinned = {}
    for line in out.splitlines():
        meta, _, path = line.partition("\t")
        pinned[path] = meta.split()[2]
    ours = [p for p in tracked(engine_dir, run) if p not in ENGINE_ONLY]
    differ = sorted(set(pinned) ^ set(ours))
    for path in sorted(set(pinned) & set(ours)):
        code, blob = run(["git", "hash-object", str(engine_dir / path)])
        if code != 0 or blob.strip() != pinned[path]:
            differ.append(path)
    return sorted(differ)


def compare(
    engine_dir: Path = ENGINE_DIR,
    environ=os.environ,
    run: Run = _run,
    pin_file: Path | None = None,
) -> list:
    """(ok, line) answers, or (ok, line, fix) when the fix is specific; an
    empty pin answers once."""
    pin = read_pin(pin_file or engine_dir / "gate.pin.json")
    if pin is None:
        return [(False, f"no gate pin at {pin_file or engine_dir / 'gate.pin.json'}")]
    checkout = gate_dir(environ, engine_dir)
    if not (checkout / "gate" / "common.py").exists():
        return [
            (False, f"gate {pin['version']} pinned, but no gate checkout at {checkout}")
        ]
    if is_install(checkout):
        return _compare_install(engine_dir, checkout, pin, run)
    answers = []
    code, head = run(["git", "-C", str(checkout), "rev-parse", "HEAD"])
    head = head.strip() if code == 0 else ""
    if head == pin["commit"]:
        answers.append(
            (True, f"gate checkout at the pin ({pin['version']}, {head[:7]})")
        )
    else:
        moved = f"gate checkout at {head[:7] or 'unknown'}, the engine pins"
        answers.append((False, f"{moved} {pin['version']} ({pin['commit'][:7]})"))
    code, status = run(["git", "-C", str(checkout), "status", "--porcelain"])
    if code == 0 and status.strip():
        changed = len(status.strip().splitlines())
        line = (
            f"the gate checkout has {changed} uncommitted change(s): "
            "the live guards run from its working tree, not the pin"
        )
        fix = (
            f"commit or discard them in {checkout} (git -C {checkout} status); "
            "build gate changes in a worktree"
        )
        answers.append((False, line, fix))
    differ = drift(engine_dir, checkout, pin["commit"], run)
    answers.append(_drift_answer(differ))
    return answers


def _compare_install(engine_dir: Path, install: Path, pin: dict, run: Run) -> list:
    """An installed gate has no HEAD and no working tree: its VERSION file
    says which tag it is, and its files are compared by bytes."""
    try:
        version = (install / "VERSION").read_text().strip()
    except OSError:
        version = ""
    if version == pin["version"]:
        answers = [(True, f"gate install at the pin ({version}) in {install}")]
    else:
        answers = [(
            False,
            (
                f"gate install at {version or 'unknown'} in {install}, "
                f"the engine pins {pin['version']} ({pin['commit'][:7]})"
            ),
        )]  # fmt: skip
    answers.append(_drift_answer(install_drift(engine_dir, install, run)))
    return answers


def _drift_answer(differ: list) -> tuple:
    if differ:
        shown = ", ".join(differ[:4]) + (
            f" and {len(differ) - 4} more" if len(differ) > 4 else ""
        )
        return (False, f"the engine's gate/ differs from the pinned gate: {shown}")
    return (True, "the engine's gate/ equals the pinned gate")


def set_pin(engine_dir: Path = ENGINE_DIR, environ=os.environ, run: Run = _run) -> dict:
    """Pin the checkout's HEAD; it must carry a v<version> tag."""
    checkout = gate_dir(environ, engine_dir)
    code, head = run(["git", "-C", str(checkout), "rev-parse", "HEAD"])
    if code != 0:
        raise RuntimeError(f"no gate checkout at {checkout}")
    code, tag = run(
        ["git", "-C", str(checkout), "describe", "--tags", "--exact-match", "HEAD"]
    )
    if code != 0 or not tag.strip().startswith("v"):
        raise RuntimeError("the gate checkout's HEAD has no v<version> tag")
    pin = {"version": tag.strip()[1:], "commit": head.strip()}
    (engine_dir / "gate.pin.json").write_text(json.dumps(pin, indent=2) + "\n")
    return pin


def main(argv: list) -> int:
    if argv[1:] == ["set"]:
        try:
            pin = set_pin()
        except RuntimeError as exc:
            print(exc, file=sys.stderr)
            return 1
        print(f"pinned gate {pin['version']} ({pin['commit'][:7]})")
        return 0
    if argv[1:] == ["show"]:
        answers = compare()
        for ok, line, *_ in answers:
            print(("ok   " if ok else "warn ") + line)
        return 0 if all(answer[0] for answer in answers) else 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
