"""The calls area of section 7.6: every literal ctx.call / ctx.submit target in a package's modules is an op of the
same package or listed in its `calls` (docs/design/work_packages.json)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from cad_for_ai.plugins.contract import check_calls, package_of, scan_calls, work_packages

PACKAGE = Path(importlib.util.find_spec("cad_for_ai").origin).parent  # type: ignore[arg-type]
ROOT = PACKAGE.parents[1]
WORK_PACKAGES = ROOT / "docs" / "design" / "work_packages.json"


@pytest.mark.skipif(not WORK_PACKAGES.is_file(), reason="needs the repository's docs/design/work_packages.json")
def test_literal_ctx_call_targets_are_declared() -> None:
    """Scan ops/ and lib/ (and the pipeline, mcp and serve packages) of the source tree."""
    packages = work_packages(WORK_PACKAGES)
    owner_of_op = {name: str(p["id"]) for p in packages for name in p.get("ops") or ()}
    for p in packages:
        for reserved in p.get("reserved") or ():
            owner_of_op.setdefault(str(reserved["name"]), str(p["id"]))
    allowed = {str(p["id"]): list(p.get("calls") or ()) for p in packages}
    calls = {}
    for sub in ("ops", "lib", "pipeline", "mcp", "serve"):
        for path in sorted((PACKAGE / sub).rglob("*.py")):
            found = scan_calls(path)
            if found:
                calls[path.relative_to(ROOT).as_posix()] = found
    problems = check_calls(
        calls,
        owner_of_file=lambda rel: package_of(rel, packages),
        owner_of_op=owner_of_op.get,
        allowed=allowed,
    )
    assert [p.line() for p in problems] == []
