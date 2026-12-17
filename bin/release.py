# ----------------------------------------------------------------------------
#  FILE     release.py
#  PURPOSE  Which version of each product the operator runs: release.json.
#  PART OF  retinue
#  CREATED  2026-12-17
# ----------------------------------------------------------------------------
#  WHY      engine-release-install D3: the live system runs installed copies
#           of tagged releases, not source checkouts. The instance records
#           which one is adopted per product; everything else (units, skill
#           links, the gate's folder) is derived from it.
#  READ     `release.json` in the instance repo:
#             {"opt": "~/.local/opt/retinue",          # optional
#              "products": {"gate": {"version": "0.3.4", "commit": "<sha>",
#                                    "source": "<repo>",   # optional
#                                    "dev": null,          # or a checkout
#                                    "history": [...]}}}   # optional
#           The engine's own gate.pin.json stays: it says which gate this
#           engine works with; release.json says which one was adopted.
#  GOTCHA   Missing file is normal (not yet adopted): read() returns None.
#           A malformed one raises ReleaseError; callers on the hot path
#           (gate_pin.gate_dir) fall back and leave it to the doctor.
#  GOTCHA   Stdlib only, Python 3.10: the units run system python3.
# ----------------------------------------------------------------------------
"""The operator's adopted product versions (release.json)."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import product

FILE_NAME = "release.json"
# Product -> its source repo's folder name (product.py keeps renames in one place).
PRODUCTS = {
    "engine": product.NAME,
    "gate": product.NAME + "-gate",
    "pets": product.NAME + "-pets",
    "cast": product.NAME + "-casts",
}
CURRENT = "current"


class ReleaseError(ValueError):
    """release.json exists but does not hold what it must."""


def default_opt() -> Path:
    return Path.home() / ".local" / "opt" / product.NAME


def default_file() -> Path:
    """release.json in the instance the pointer names, read at call time
    (tests repoint instance.POINTER before anything calls this)."""
    import instance

    return Path(instance.POINTER).resolve() / FILE_NAME


def _check(data: object, path: Path) -> dict:
    def bad(why: str) -> ReleaseError:
        return ReleaseError(f"{path}: {why}")

    if not isinstance(data, dict) or not isinstance(data.get("products"), dict):
        raise bad('needs a "products" object')
    if "opt" in data and not isinstance(data["opt"], str):
        raise bad('"opt" must be a path string')
    for name, entry in data["products"].items():
        if name not in PRODUCTS:
            raise bad(f"unknown product {name!r}; known: {', '.join(PRODUCTS)}")
        if not isinstance(entry, dict):
            raise bad(f"{name} must be an object")
        for key in ("version", "commit"):
            if not isinstance(entry.get(key), str) or not entry[key]:
                raise bad(f"{name}.{key} must be a non-empty string")
        for key in ("source", "dev"):
            if entry.get(key) is not None and not isinstance(entry[key], str):
                raise bad(f"{name}.{key} must be a path string or null")
        if not isinstance(entry.get("history", []), list):
            raise bad(f"{name}.history must be a list")
    return data


def read(path: Path | None = None) -> dict | None:
    """The release file, checked; None when there is none yet."""
    path = path or default_file()
    try:
        text = path.read_text()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ReleaseError(f"{path}: {exc}") from exc
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ReleaseError(f"{path}: not JSON: {exc}") from exc
    return _check(data, path)


def write(data: dict, path: Path | None = None) -> None:
    """Check, then replace the file atomically."""
    path = path or default_file()
    _check(data, path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".release.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as out:
            out.write(json.dumps(data, indent=2) + "\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def opt_dir(data: dict | None) -> Path:
    opt = (data or {}).get("opt")
    return Path(opt).expanduser() if opt else default_opt()


def product_dir(name: str, data: dict | None) -> Path | None:
    """Where a product runs from: its `dev` checkout when set, else
    `<opt>/<product>/current`. None when release.json doesn't list it."""
    entry = (data or {}).get("products", {}).get(name)
    if entry is None:
        return None
    if entry.get("dev"):
        return Path(entry["dev"]).expanduser()
    return opt_dir(data) / name / CURRENT


def stable_dir(name: str, running: Path, path: Path | None = None) -> Path:
    """The folder to write into units and links for a product (D7): the one
    release.json adopts (`<opt>/<product>/current`, or its `dev` checkout),
    left unresolved so a flip of `current` moves them all at once. `running`
    (the code's own folder) when nothing is adopted, release.json is
    malformed (the doctor reports it) or the adopted folder is missing: a
    broken `current` must not leave units pointing at nothing."""
    try:
        adopted = product_dir(name, read(path))
    except ReleaseError:
        adopted = None
    return adopted if adopted is not None and adopted.is_dir() else running


def source_dir(name: str, data: dict | None, engine_dir: Path) -> Path:
    """The product's source repo: release.json's `source`, else the folder
    beside the engine's (today's layout)."""
    entry = (data or {}).get("products", {}).get(name) or {}
    if entry.get("source"):
        return Path(entry["source"]).expanduser()
    return engine_dir.parent / PRODUCTS[name]
