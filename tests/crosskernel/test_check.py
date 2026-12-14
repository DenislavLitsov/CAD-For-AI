"""Cross-kernel agreement of the manufacturing checks (ARCHITECTURE.md 2.5 rule 5, 8.11, 12.1): each check run on a
B-rep fixture (tessellated by the op at tess_tol_mm) and on its tessellation by kernel.convert.to_mesh at the default
0.01 mm / 2 deg gives the same verdict and counts, and metrics within the bands the two runs declare (abs_<unit>,
plus 1 % for areas, the tessellation's chord effect on projected and swept areas). measure.draft and
measure.features are other packages' ops and are stubbed."""

from __future__ import annotations

from typing import Any

import pytest

pytestmark = pytest.mark.brep

_NO_HOLES = {"holes": {"cols": ["ref", "d_mm", "depth_mm", "through"], "rows": []}}


def _pair(name: str, **params: Any) -> tuple[Any, Any]:
    """(B-rep fixture, its tessellation at 0.01 mm / 2 deg)."""
    from cad_for_ai.kernel.convert import to_mesh
    from cad_for_ai.kernel.fixtures import get_fixture

    brep, _ = get_fixture(name, kernel="brep", **params)
    return brep, to_mesh(brep, tol_mm=0.01, angle_deg=2.0)


def _close(a: float, b: float, unit: str, accs: list[dict[str, float]], rel: float = 0.0) -> bool:
    band = sum(float(acc.get(f"abs_{unit}", 0.0)) for acc in accs) + rel * max(abs(a), abs(b))
    return abs(a - b) <= band + 1e-9


@pytest.mark.parametrize(
    ("name", "params"), [("chamfer_block", {"angle_deg": 40}), ("chamfer_block", {}), ("tube", {})]
)
def test_fdm_agrees(name: str, params: dict[str, Any]) -> None:
    """check.fdm: layers, islands and verdict equal; overhang_mm2 within abs_mm2 + 1 % (the 40 deg chamfer's
    pi (10^2 - 5^2) = 235.6 on both; the 45 deg chamfer and the tube 0 on both)."""
    from cad_for_ai.testing import call

    brep, mesh = _pair(name, **params)
    a, b = call("check.fdm", model=brep), call("check.fdm", model=mesh)
    assert a.data["layers"] == b.data["layers"] and a.data["islands"] == b.data["islands"]
    assert _close(a.data["overhang_mm2"], b.data["overhang_mm2"], "mm2", [a.accuracy, b.accuracy], rel=0.01)
    assert a.verdict == b.verdict
    assert a.method == "tess" and b.method == "exact_mesh"


@pytest.mark.parametrize("name", ["bracket", "hollow_sphere", "chamfer_block"])
def test_solid_agrees(name: str) -> None:
    """check.solid: a valid B-rep and its tessellation are both valid, watertight, one body (two shells for the
    hollow sphere are one body), with no open, non-manifold, duplicate or degenerate triangles."""
    from cad_for_ai.testing import call

    brep, mesh = _pair(name)
    a, b = call("check.solid", model=brep), call("check.solid", model=mesh)
    for key in ("valid", "watertight", "manifold", "bodies"):
        assert a.data[key] == b.data[key], key
    for key in ("open_edges", "nonmanifold_edges", "duplicate_tris", "degenerate_tris"):
        assert a.data[key] == b.data[key] == 0, key
    assert a.verdict == b.verdict == "pass"


def test_cnc_agrees_on_the_bracket() -> None:
    """check.cnc from -z on the bracket: nothing inaccessible and no inner corner or pocket on either kernel; the
    walls within abs_mm."""
    from cad_for_ai.testing import call, stub_op

    brep, mesh = _pair("bracket")
    with stub_op("measure.features", returns=_NO_HOLES):
        a, b = call("check.cnc", model=brep), call("check.cnc", model=mesh)
    assert a.data["inaccessible_area_mm2"] == b.data["inaccessible_area_mm2"] == 0.0
    assert a.data["min_inner_radius_mm"] is None and b.data["min_inner_radius_mm"] is None
    assert a.data["max_depth_width_ratio"] is None and b.data["max_depth_width_ratio"] is None
    assert _close(a.data["thin_wall_min_mm"], b.data["thin_wall_min_mm"], "mm", [a.accuracy, b.accuracy])
    assert a.verdict == b.verdict


def test_molding_agrees_on_the_chamfer_block() -> None:
    """check.molding on the chamfer block (pull +z): no undercut on either kernel (the chamfer faces down, the
    lower half releases it); wall extremes within abs_mm; the same corner count."""
    from cad_for_ai.testing import call, stub_op

    brep, mesh = _pair("chamfer_block")
    faces = {"cols": ["ref", "min_deg", "max_deg", "area_mm2"], "rows": [["chamfer_block.top", 90.0, 90.0, 314.2]]}
    draft = {"min_draft_deg": 0.0, "area_below_mm2": 0.0, "negative_area_mm2": 0.0, "faces": faces}
    with stub_op("measure.draft", returns=draft):
        a, b = call("check.molding", model=brep), call("check.molding", model=mesh)
    assert a.data["undercut_area_mm2"] == pytest.approx(0.0, abs=1e-6)
    assert b.data["undercut_area_mm2"] == pytest.approx(0.0, abs=1e-6)
    assert _close(a.data["wall_min_mm"], b.data["wall_min_mm"], "mm", [a.accuracy, b.accuracy])
    assert _close(a.data["wall_max_mm"], b.data["wall_max_mm"], "mm", [a.accuracy, b.accuracy])
    assert a.data["sharp_internal_corners"] == b.data["sharp_internal_corners"]
