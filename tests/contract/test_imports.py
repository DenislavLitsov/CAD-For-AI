"""The import area of section 7.6 (lazy imports, 2.2): importing cad_for_ai, any op module, any CLI command module,
cad_for_ai.mcp, cad_for_ai.serve or cad_for_ai.pipeline loads none of the heavy libraries and prints nothing; with
the slow marker, each module also stays within 0.3 s over `import cad_for_ai` (fresh interpreter, best of 3).

Modules are listed from the source tree without importing them; one probe interpreter imports them all with the
heavy-library blocker, and each blocked attempt is charged to the module whose code made it."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from cad_for_ai.plugins.contract import Problem, check_import

PACKAGE = Path(importlib.util.find_spec("cad_for_ai").origin).parent  # type: ignore[arg-type]


def _modules() -> list[str]:
    out = ["cad_for_ai", "cad_for_ai.mcp", "cad_for_ai.serve", "cad_for_ai.pipeline"]
    for sub in ("ops", "cli/commands"):
        base = PACKAGE / sub
        for path in sorted(base.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            rel = path.relative_to(PACKAGE).with_suffix("")
            parts = list(rel.parts)
            if parts[-1] == "__init__":
                parts = parts[:-1]
            out.append(".".join(["cad_for_ai", *parts]))
    return sorted(set(out))


MODULES = _modules()
_RESULTS: dict[str, list[Problem]] = {}


def _probe() -> dict[str, list[Problem]]:
    if not _RESULTS:
        _RESULTS.update(check_import(MODULES))
    return _RESULTS


@pytest.mark.parametrize("module", MODULES)
def test_no_heavy_import_and_no_output(module: str) -> None:
    """No module-level import of scipy, shapely, skimage, trimesh, networkx, OCP, build123d, pyvista, vtk, mcp,
    yaml, ezdxf or psutil; nothing printed at import; the import succeeds."""
    problems = _probe()[module]
    assert [p.line() for p in problems] == []


@pytest.mark.slow
@pytest.mark.parametrize("module", MODULES)
def test_import_time_budget(module: str) -> None:
    """Importing the module adds < 0.3 s over `import cad_for_ai` (fresh interpreter, best of 3)."""
    problems = check_import([module], timing=True)[module]
    assert [p.line() for p in problems if p.check == "import_time"] == []
