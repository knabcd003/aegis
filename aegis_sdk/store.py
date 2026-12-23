"""The content library on disk.

Layout: ``<root>/<item_id>/v<major>_<minor>_<patch>.py``, one item class per file, plus a
generated ``<root>/catalog.json`` that agents search. Several roots can be loaded together,
so a private library can live in its own folder: pass its path, or set AEGIS_LIBRARY_PATHS.
This repo's own library holds public versions only; ``aegis_sdk.publish`` moves a version there.

    python -m aegis_sdk.store            # run every gate and rewrite catalog.json
    python -m aegis_sdk.store PATH ...   # the same for other roots
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Iterable

from aegis_sdk.gates import GateReport, GateResult, Issue
from aegis_sdk.items import Block, Item, Model, Source
from aegis_sdk.library import Library, LibraryError

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ROOT = REPO_ROOT / "library"
CATALOG = "catalog.json"
_VERSION_FILE = re.compile(r"^v(\d+)_(\d+)_(\d+)\.py$")


def library_roots() -> list[Path]:
    extra = [Path(p).expanduser() for p in os.environ.get("AEGIS_LIBRARY_PATHS", "").split(os.pathsep) if p]
    return [DEFAULT_ROOT, *extra]


def _sdk_hash() -> str:
    h = hashlib.sha256()
    for p in sorted((REPO_ROOT / "aegis_sdk").rglob("*.py")):
        h.update(p.read_bytes())
    return h.hexdigest()[:16]


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def _import(path: Path, root: Path) -> ModuleType:
    # By path, never as "library.x": another project's own library folder may come first on sys.path
    tag = hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:8]
    name = f"aegis_lib_{tag}_{path.parent.name}_{path.stem}"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        del sys.modules[name]
        raise
    return module


def _item_in(path: Path, root: Path) -> type[Item]:
    module = _import(path, root)
    found = [v for v in vars(module).values() if isinstance(v, type) and issubclass(v, (Block, Model, Source))
             and v.__module__ == module.__name__]
    if len(found) != 1:
        raise LibraryError(f"{path} must define exactly one item, found {[c.__name__ for c in found]}")
    cls = found[0]
    want = (path.parent.name, ".".join(_VERSION_FILE.match(path.name).groups()))
    if (cls.id, cls.version) != want:
        raise LibraryError(f"{path} defines {cls.key()}, but its location says {'@'.join(want)}")
    return cls


def item_files(root: Path) -> list[Path]:
    return sorted(p for p in root.glob("*/v*.py") if _VERSION_FILE.match(p.name))


def load_library(roots: Iterable[Path | str] | None = None, verify: bool = False) -> Library:
    """Load every item. Gates re-run only for files (or an SDK) changed since the catalog was built."""
    lib, sdk, seen, loaded = Library(), _sdk_hash(), {}, set()
    for root in map(Path, roots if roots is not None else library_roots()):
        if not root.is_dir():
            raise LibraryError(f"library root {root} does not exist")
        cat_path = root / CATALOG
        cat = json.loads(cat_path.read_text()) if cat_path.exists() else {}
        known = {i["key"]: i["file_hash"] for i in cat.get("items", [])} if cat.get("sdk_hash") == sdk else {}
        for path in item_files(root):
            place = (path.parent.name, path.name)
            if seen.setdefault(place, _file_hash(path)) != _file_hash(path):
                raise LibraryError(f"{path} differs from another library's copy of the same version; bump its version")
            if place in loaded:
                continue  # a published version, identical in both libraries
            loaded.add(place)
            cls = _item_in(path, root)
            if not verify and known.get(cls.key()) == _file_hash(path):
                lib.add_verified(cls)
                continue
            report = lib.register(cls)
            if not report.passed:
                raise LibraryError(f"{cls.key()} fails its gates:\n{report}")
    return lib


def build_catalog(root: Path | str = DEFAULT_ROOT) -> tuple[Path, dict[str, GateReport]]:
    """Run every gate on every item in ``root`` and write catalog.json if all pass."""
    root, lib, items, reports = Path(root), Library(), [], {}
    for path in item_files(root):
        cls = _item_in(path, root)
        reports[cls.key()] = report = lib.register(cls)
        if root.resolve() == DEFAULT_ROOT and cls.manifest.visibility != "public":
            report.results.append(GateResult("visibility", "fail", [Issue(
                "private_in_public_library", f"{cls.key()} is private, but this library is public",
                "Keep it in your own library folder, or set visibility='public' in its Manifest.")]))
        items.append({**cls.describe(), "file": str(path.relative_to(root)), "file_hash": _file_hash(path)})
    if all(r.passed for r in reports.values()):
        out = {"sdk_hash": _sdk_hash(), "items": sorted(items, key=lambda i: i["key"])}
        (root / CATALOG).write_text(json.dumps(out, indent=2, default=str) + "\n")
    return root / CATALOG, reports


if __name__ == "__main__":
    ok = True
    for r in ([Path(a) for a in sys.argv[1:]] or [DEFAULT_ROOT]):
        path, reports = build_catalog(r)
        for key, rep in reports.items():
            print(f"{'PASS' if rep.passed else 'FAIL'}  {key}")
            if not rep.passed:
                ok = False
                print(rep)
        print(f"{'wrote' if ok else 'NOT written:'} {path}")
    sys.exit(0 if ok else 1)
