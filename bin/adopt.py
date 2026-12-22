# ----------------------------------------------------------------------------
#  FILE     adopt.py
#  PURPOSE  Make an installed release the one that runs: canary, flip, record.
#  PART OF  retinue
#  CREATED  2026-12-17
# ----------------------------------------------------------------------------
#  WHY      engine-release-install D2/D4/D6/D7: units, links and the gate's
#           folder name <opt>/<product>/current. Adopting a version is one
#           symlink flip after its canary passes; rollback is the flip back.
#           Nothing is re-rendered, so a rollback can't fail half-way.
#  READ     release.json (release.py) records the adopted version and the
#           history; install.py makes a version folder when it is missing.
#           Restarts only on --restart; the OpenCode server unit needs
#           --restart-server too, because restarting it ends live sessions.
#  GOTCHA   A failed canary leaves `current` and release.json untouched.
#           The gate and the engine must agree: the engine's gate.pin.json
#           names the gate version it works with. An engine that moves the
#           pin is adopted with its gate (--with-gate): both canaries, the
#           engine's against the new gate, then both flips.
# ----------------------------------------------------------------------------
"""Adopt an installed release of a product.

Usage:
    python3 bin/adopt.py <product> <version>    # install if missing, canary, flip
    python3 bin/adopt.py engine <version> --with-gate <version>   # a pin bump: both at once
    python3 bin/adopt.py <product> --previous   # flip back to the last adopted
    python3 bin/adopt.py <product> --dev <dir>  # run a checkout on purpose
    python3 bin/adopt.py <product> --no-dev     # back to the adopted version
  options: --opt DIR --source DIR --restart [--restart-server]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import install
import product
import release

ENGINE_DIR = Path(__file__).resolve().parent.parent
SERVER_UNIT = product.unit("opencode.service")
# The units that load a product's code and must restart to run a new version.
# Timers and per-run job units start fresh each time and need nothing.
UNITS = {
    "engine": [SERVER_UNIT],
    "gate": [SERVER_UNIT],
    "pets": [product.unit("pets-pulse.service")],
    "cast": [],
}
HISTORY_KEEP = 10
# Scratch for the engine canary; not /tmp (see canary_engine).
CANARY_ROOT = (
    Path.home() / ".cache" / product.NAME / "canary"
)  # = delegate_canary.SCRATCH_ROOT
GATE_CONFIG = Path.home() / ".config" / release.PRODUCTS["gate"]

Canary = Callable[[Path], tuple]  # (ok, reason)


class AdoptError(RuntimeError):
    """Adoption refused or failed; `current` was not moved."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _python(args: list, prefix: list = (), run=subprocess.run) -> tuple:
    # -E -s as the units run it: -I would also drop the script's own folder.
    done = run(
        [*prefix, sys.executable, "-E", "-s", *args],
        check=False, capture_output=True, text=True, timeout=300,
    )  # fmt: skip
    last = (done.stdout + done.stderr).strip().splitlines()
    return done.returncode, last[-1] if last else ""


def _pin_version(engine: Path) -> str | None:
    try:
        return json.loads((engine / "gate.pin.json").read_text())["version"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


INSTANCE_SKIP = shutil.ignore_patterns(".git", "bin", ".wt--*", "node_modules", "__pycache__")  # fmt: skip


def engine_box(new: Path, scratch: Path, instance_home: Path) -> list:
    """The argv prefix that runs the new engine against a scratch copy of
    the instance (its `bin` -> the new engine), under bwrap: the real files
    read-only, the product's config/state/data folders replaced by scratch
    ones, no network. The live pointer can't be repointed, so it is hidden."""
    inst = scratch / "instance"
    shutil.copytree(instance_home, inst, ignore=INSTANCE_SKIP, symlinks=True)
    (inst / "bin").symlink_to(new / "bin")
    box = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
           "--bind", str(scratch), str(scratch)]  # fmt: skip
    for live, name in (
        (product.config_dir(), "config"),
        (product.state_dir(), "state"),
        (product.data_dir(), "data"),
        # The gate's policy hashes the files it was built from; the box's
        # own is written by the new engine (canary_engine).
        (GATE_CONFIG, "gate-config"),
    ):
        (scratch / name).mkdir()
        if live.is_dir():
            box += ["--bind", str(scratch / name), str(live)]
    (scratch / "config" / "instance").symlink_to(inst)
    secrets = Path.home() / ".secrets"
    if secrets.exists():
        box += ["--tmpfs", str(secrets)]
    return box + ["--unshare-net", "--die-with-parent", "--chdir", str(inst)]


def canary_engine(
    new: Path, delegate_to: str | None = None, gate: Path | None = None
) -> tuple:
    """The new engine, sandboxed against a scratch instance: its instance
    check, its gate policy (the gate must accept it), the doctor, and one
    delegation answered by the canary stub (delegate_canary.py) through
    `gate` (a gate root), else the gate that runs now. `delegate_to`
    defaults to the doctor agent."""
    import delegate_canary
    import gate_pin
    import instance

    if not shutil.which("bwrap"):
        return False, "bwrap is missing: the engine canary runs in a sandbox"
    # Not /tmp: each headless run mounts its own empty /tmp, which would
    # hide the scratch instance from the delegation.
    CANARY_ROOT.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix="engine-", dir=CANARY_ROOT))
    try:
        home = instance.resolve_pointer(instance.DEFAULT_POINTER)
        box = engine_box(new, scratch, home) + [
            "env",
            f"{gate_pin.GATE_DIR_ENV}={gate or gate_pin.gate_dir()}",
            f"{delegate_canary.SCRATCH_ENV}={scratch / 'instance'}",
        ]
        bin_dir = new / "bin"
        steps = (
            ("instance.py check", [bin_dir / "instance.py", "check"], (0,)),
            ("gate_policy.py write", [bin_dir / "gate_policy.py", "write"], (0,)),
            (
                "doctor.py --area instance",
                [bin_dir / "doctor.py", "--area", "instance"],
                (0, 1),
            ),
            (
                "one delegation",
                [bin_dir / "delegate_canary.py", delegate_to or doctor_agent(home)],
                (0,),
            ),
        )
        for what, args, ok in steps:
            code, last = _python([str(a) for a in args], prefix=box)
            if code not in ok:
                return False, f"{what} failed: {last}"
        return True, "instance check, gate policy, doctor and one delegation ran from the new engine, sandboxed"  # fmt: skip
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def doctor_agent(home: Path) -> str:
    """The roster's doctor agent: personal, read-only, always present."""
    roster = json.loads((home / "roster.json").read_text())
    for agent_id, record in roster["agents"].items():
        if record.get("role") == "doctor":
            return agent_id
    raise AdoptError("no agent with role doctor to run the delegation canary")


def canary_gate(new: Path) -> tuple:
    import instance
    import opencode_gate

    try:
        oc = instance.require_opencode_bin()
    except instance.InstanceError as exc:
        return False, str(exc)
    verdict = opencode_gate.gate_live(str(oc), new / "gate" / "opencode")
    return verdict.live, verdict.reason


def canary_pets(new: Path) -> tuple:
    code, last = _python([str(new / "pulse" / "pulse.py")])
    # No arguments prints the usage and exits 2: the script loads.
    return (code == 2, "the pulse loads") if code == 2 else (False, f"pulse: {last}")


def canary_cast(new: Path) -> tuple:
    import cast

    cards = 0
    for folder in sorted(p for p in new.iterdir() if p.is_dir() and not p.name.startswith(".")):  # fmt: skip
        for card in sorted(folder.glob("*.md")):
            if card.name.upper() == "README.MD":
                continue
            try:
                cast.load_card(folder, card.stem)
            except cast.CastError as exc:
                return False, str(exc)
            cards += 1
    return (cards > 0, f"{cards} cards parse") if cards else (False, "no cards")


CANARIES: dict = {
    "engine": canary_engine,
    "gate": canary_gate,
    "pets": canary_pets,
    "cast": canary_cast,
}


def check_pair(name: str, new: Path, data: dict | None, engine_dir: Path) -> None:
    """The engine's gate pin and the gate's version must agree."""
    products = (data or {}).get("products", {})
    if name == "gate":
        engine = release.product_dir("engine", data) if "engine" in products else None
        want = _pin_version(engine or engine_dir)
        got = (new / "VERSION").read_text().strip() if (new / "VERSION").exists() else None  # fmt: skip
        if want and got != want:
            raise AdoptError(f"the engine pins gate {want}; this is {got or 'unversioned'}: adopt it with the engine that pins it (adopt.py engine <version> --with-gate {got})")  # fmt: skip
    if name == "engine" and "gate" in products:
        want = _pin_version(new)
        got = products["gate"]["version"]
        if want and got != want:
            raise AdoptError(f"this engine pins gate {want}; gate {got} is adopted: adopt both (adopt.py engine <version> --with-gate {want})")  # fmt: skip


def flip(link: Path, version: str) -> None:
    """Point `link` at the sibling folder `version`, atomically."""
    tmp = link.with_name(f".{link.name}.{os.getpid()}")
    tmp.unlink(missing_ok=True)
    tmp.symlink_to(version)
    os.replace(tmp, link)


def restart(units: list, allow_server: bool, run=subprocess.run) -> list:
    """Restart units; the server only when allowed. Returns lines to show."""
    lines = []
    for unit in units:
        if unit == SERVER_UNIT and not allow_server:
            lines.append(f"not restarted (ends live sessions): systemctl --user restart {unit}")  # fmt: skip
            continue
        done = run(["systemctl", "--user", "restart", unit], check=False, capture_output=True, text=True)  # fmt: skip
        lines.append(f"restarted {unit}" if done.returncode == 0 else f"restart {unit} failed: {done.stderr.strip()}")  # fmt: skip
    return lines


def adopt(
    name: str,
    version: str,
    *,
    release_file: Path,
    engine_dir: Path = ENGINE_DIR,
    source: Path | None = None,
    opt: Path | None = None,
    canaries: dict = CANARIES,
    installer=install.install,
) -> dict:
    """Install if missing, run the canary, flip `current`, record. Returns
    the product's new release.json entry."""
    data = _read(release_file, opt)
    new, source = _prepare(name, version, data, engine_dir, source, installer)
    check_pair(name, new, data, engine_dir)
    ok, reason = canaries[name](new)
    if not ok:
        raise AdoptError(f"canary failed, nothing changed: {reason}")
    entry = _entry(data, name, new, source)
    flip(new.parent / release.CURRENT, version)
    data["products"][name] = entry
    release.write(data, release_file)
    return entry


def adopt_pair(
    engine_version: str,
    gate_version: str,
    *,
    release_file: Path,
    engine_dir: Path = ENGINE_DIR,
    opt: Path | None = None,
    canaries: dict = CANARIES,
    installer=install.install,
) -> dict:
    """An engine and the gate it pins, as one adoption: both installed if
    missing, the gate's canary, the engine's against the new gate, then both
    flips and one release.json write. Any failure changes nothing. Returns
    {"engine": entry, "gate": entry}. Sources come from release.json."""
    data = _read(release_file, opt)
    gate, gate_src = _prepare("gate", gate_version, data, engine_dir, None, installer)
    engine, engine_src = _prepare("engine", engine_version, data, engine_dir, None, installer)  # fmt: skip
    want = _pin_version(engine)
    got = (gate / "VERSION").read_text().strip() if (gate / "VERSION").exists() else None  # fmt: skip
    if want != got:
        raise AdoptError(f"engine {engine_version} pins gate {want}, not {got or 'an unversioned gate'}")  # fmt: skip
    ok, reason = canaries["gate"](gate)
    if not ok:
        raise AdoptError(f"gate canary failed, nothing changed: {reason}")
    ok, reason = canaries["engine"](engine, gate=gate)
    if not ok:
        raise AdoptError(f"engine canary (with gate {gate_version}) failed, nothing changed: {reason}")  # fmt: skip
    entries = {
        "gate": _entry(data, "gate", gate, gate_src),
        "engine": _entry(data, "engine", engine, engine_src),
    }
    # The gate first: until the engine flips too, the running engine is
    # paired with a gate one patch newer, never with a gate it is older than.
    flip(gate.parent / release.CURRENT, gate_version)
    flip(engine.parent / release.CURRENT, engine_version)
    data["products"].update(entries)
    release.write(data, release_file)
    return entries


def _read(release_file: Path, opt: Path | None) -> dict:
    data = release.read(release_file) or {"products": {}}
    if opt is not None:
        data["opt"] = str(opt)
    return data


def _prepare(name, version, data, engine_dir, source, installer) -> tuple:
    """The version folder, installed if missing, and the source it came from
    (None when it was already there)."""
    new = release.opt_dir(data) / name / version
    if not new.exists():
        source = source or release.source_dir(name, data, engine_dir)
        try:
            installer(name, f"v{version}", source, release.opt_dir(data))
        except install.InstallError as exc:
            raise AdoptError(str(exc)) from exc
    return new, source


def _entry(data: dict, name: str, new: Path, source: Path | None) -> dict:
    """The product's next release.json entry; the one it replaces goes to
    history."""
    marker = json.loads((new / install.MARKER).read_text())
    old = data["products"].get(name)
    history = list((old or {}).get("history", []))
    if old and old["version"] != new.name:
        history.append({"version": old["version"], "commit": old["commit"], "until": _now()})  # fmt: skip
    return {
        "version": new.name,
        "commit": marker["commit"],
        "source": str(source or (old or {}).get("source") or marker.get("source")),
        "dev": (old or {}).get("dev"),
        "history": history[-HISTORY_KEEP:],
    }


def previous(name: str, *, release_file: Path, **kw) -> dict:
    """Adopt the last version in history (its canary runs again)."""
    data = release.read(release_file)
    entry = (data or {}).get("products", {}).get(name)
    if not entry or not entry.get("history"):
        raise AdoptError(f"no earlier {name} version recorded")
    back = entry["history"][-1]["version"]
    done = adopt(name, back, release_file=release_file, **kw)
    # adopt() appended the version rolled back from; the one rolled back to
    # is now current, so it leaves the history (it sits just before).
    del done["history"][-2]
    data = release.read(release_file)
    data["products"][name] = done
    release.write(data, release_file)
    return done


def set_dev(name: str, checkout: Path | None, *, release_file: Path) -> dict:
    data = release.read(release_file)
    entry = (data or {}).get("products", {}).get(name)
    if entry is None:
        raise AdoptError(f"adopt a {name} version first; dev overrides an adopted one")
    if checkout is not None and not checkout.is_dir():
        raise AdoptError(f"{checkout} is not a folder")
    entry["dev"] = str(checkout) if checkout else None
    release.write(data, release_file)
    return entry


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("product", choices=sorted(release.PRODUCTS))
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("version", nargs="?")
    what.add_argument("--previous", action="store_true")
    what.add_argument("--dev", type=Path)
    what.add_argument("--no-dev", action="store_true")
    parser.add_argument("--opt", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--restart", action="store_true")
    parser.add_argument("--restart-server", action="store_true")
    parser.add_argument("--with-gate", metavar="VERSION")
    args = parser.parse_args(argv)
    if args.with_gate and (args.product != "engine" or not args.version):
        parser.error("--with-gate goes with: engine <version> --with-gate <version>")
    path = release.default_file()
    try:
        if args.with_gate:
            pair = adopt_pair(args.version.removeprefix("v"), args.with_gate.removeprefix("v"), release_file=path, opt=args.opt)  # fmt: skip
            for name in ("gate", "engine"):
                print(f"adopted {name} {pair[name]['version']} ({pair[name]['commit'][:7]})")  # fmt: skip
        elif args.dev or args.no_dev:
            entry = set_dev(args.product, args.dev and args.dev.expanduser().resolve(), release_file=path)  # fmt: skip
            print(f"{args.product} runs from {entry['dev'] or 'its adopted version ' + entry['version']}")  # fmt: skip
        elif args.previous:
            entry = previous(args.product, release_file=path, source=args.source, opt=args.opt)  # fmt: skip
            print(f"rolled {args.product} back to {entry['version']}")
        else:
            version = args.version.removeprefix("v")
            entry = adopt(args.product, version, release_file=path, source=args.source, opt=args.opt)  # fmt: skip
            print(f"adopted {args.product} {entry['version']} ({entry['commit'][:7]})")
    except (AdoptError, release.ReleaseError) as exc:
        print(f"adopt: {exc}", file=sys.stderr)
        return 1
    units = UNITS[args.product]
    if units and args.restart:
        print("\n".join(restart(units, args.restart_server)))
    elif units:
        print("restart to run it: " + ", ".join(units) + " (--restart)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
