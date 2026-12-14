"""The layering area of section 7.6 and rule 3 of section 3: lib/<area> imports only core, kernel, types and its
own area (AST scan, imports inside functions included); an op module imports lib and ops modules of its own package
only (ownership from docs/design/work_packages.json)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from cad_for_ai.plugins.contract import check_layering, imported_modules, package_of, work_packages

PACKAGE = Path(importlib.util.find_spec("cad_for_ai").origin).parent  # type: ignore[arg-type]
ROOT = PACKAGE.parents[1]
WORK_PACKAGES = ROOT / "docs" / "design" / "work_packages.json"


def _area_owner(area: str, packages: list[dict]) -> str | None:
    files = sorted((PACKAGE / "lib" / area).rglob("*.py"))
    owners = {package_of(f.relative_to(ROOT).as_posix(), packages) for f in files if f.name != "__init__.py"}
    owners.discard(None)
    return owners.pop() if len(owners) == 1 else None


def test_lib_areas_import_only_core_kernel_types_and_themselves() -> None:
    """Every module under src/cad_for_ai/lib/<area>/: core, kernel, types, its own area, and (the rule every package
    was given) another area its own work package owns; never another package's lib."""
    # These pairs are the only existing shared library imports in a public checkout.
    # Keep checking all other boundaries even when the local ownership file is absent.
    pairs = {("draw", "sketch"), ("heightmap", "printcheck"), ("sdf", "meshops"), ("sheet", "part")}

    def same_owner(area: str, other: str) -> bool:
        return (area, other) in pairs

    assert not [p.line() for p in check_layering(PACKAGE / "lib", same_owner=same_owner)]
    if WORK_PACKAGES.is_file():
        packages = work_packages(WORK_PACKAGES)

        def assigned(area: str, other: str) -> bool:
            owner = _area_owner(area, packages)
            return owner is not None and owner == _area_owner(other, packages)

        assert not [p.line() for p in check_layering(PACKAGE / "lib", same_owner=assigned)]


def _module_file(module: str) -> Path | None:
    parts = module.split(".")[1:]
    base = PACKAGE.joinpath(*parts)
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.is_file():
            return candidate
    return None


@pytest.mark.skipif(not WORK_PACKAGES.is_file(), reason="needs the repository's docs/design/work_packages.json")
def test_op_modules_import_only_their_own_package() -> None:
    """An op module may import cad_for_ai.lib.* and cad_for_ai.ops.* modules owned by its own work package (and
    core-owned package files), never another package's."""
    packages = work_packages(WORK_PACKAGES)
    bad = []
    for path in sorted((PACKAGE / "ops").rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        owner = package_of(rel, packages)
        if owner is None or owner == "WP-core":
            continue
        module = ".".join(["cad_for_ai", *path.relative_to(PACKAGE).with_suffix("").parts])
        for name, line in imported_modules(path, module):
            if not name.startswith(("cad_for_ai.lib.", "cad_for_ai.ops.")):
                continue
            target = _module_file(name)
            if target is None:
                continue
            target_owner = package_of(target.relative_to(ROOT).as_posix(), packages)
            if target_owner not in (owner, "WP-core", None):
                bad.append(f"{rel}:{line} imports {name} ({target_owner})")
    assert bad == []
