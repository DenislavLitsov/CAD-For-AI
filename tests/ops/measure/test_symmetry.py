"""measure.symmetry acceptance: a 10 x 20 x 30 box, a hexagonal prism, an L bracket, a B-rep
cylinder (any-angle axis) and the tolerance that decides what counts as symmetric."""

from __future__ import annotations

import math

import manifold3d as m3d
import pytest

import cad_for_ai
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.ops.measure import symmetry as _symmetry  # noqa: F401 - registers measure.symmetry
from cad_for_ai.testing import approx, call


def _rows(res: object, key: str) -> list[list[object]]:
    return res.data[key]["rows"]  # type: ignore[attr-defined]


def test_box_has_three_planes() -> None:
    """The box 10 x 20 x 30 (x, y centred, z 0..30) is symmetric about x = 0, y = 0 and z = 15 (three planes through
    its centroid, normals sign-normalised) and turns onto itself by 180 deg about the three axes through (0, 0, 15)."""
    res = call("measure.symmetry", model="fixture:box")
    planes = _rows(res, "planes")
    assert [p[0] for p in planes] == [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    assert [p[1] for p in planes] == approx([0.0, 0.0, 15.0], abs=1e-9)
    assert all(p[2] < 1e-9 for p in planes)
    axes = _rows(res, "axes")
    assert len(axes) == 3 and all(a[2] == 2 and a[1] == approx([0, 0, 15], abs=1e-9) for a in axes)
    assert res.summary == "3 mirror planes, 3 axes (highest: 2-fold axis) through [0.0, 0.0, 15.0]"


def test_hexagonal_prism_planes_and_axis() -> None:
    """A regular hexagonal prism (fixture prism n 6, r 10, h 20): 6 planes through the axis (through the vertices
    and through the edge midpoints) plus the mid-height plane z = 10, so 7 planes; the axis z is 6-fold (a turn by
    2 pi / 6 maps the prism onto itself), and 6 more 2-fold axes lie in the mid plane."""
    res = call("measure.symmetry", model="fixture:prism:n=6", max_planes=12)
    planes = _rows(res, "planes")
    assert len(planes) == 7
    assert sum(1 for p in planes if abs(p[0][2]) == approx(1.0)) == 1  # the mid-height plane
    axes = _rows(res, "axes")
    assert axes[0][0] == approx([0.0, 0.0, 1.0], abs=1e-9) and axes[0][2] == 6
    assert axes[0][1] == approx([0.0, 0.0, 10.0], abs=1e-9)
    assert sorted(a[2] for a in axes[1:]) == [2] * 6


def test_l_bracket_has_one_plane() -> None:
    """An L bracket with unequal legs (30 and 20 long, 2 thick) extruded 10: its only mirror is the mid plane of the
    extrusion, z = 5 (the legs differ, so the diagonal is no mirror), and it has no rotation axis."""
    outline = [(0, 0), (30, 0), (30, 2), (2, 2), (2, 20), (0, 20)]
    solid = m3d.Manifold.extrude(m3d.CrossSection([outline]), 10)
    cad_for_ai.save(MeshModel.from_manifold(solid, feature="l_bar"), "lbar")
    res = call("measure.symmetry", model="lbar")
    planes = _rows(res, "planes")
    assert len(planes) == 1 and planes[0][0] == [0.0, 0.0, 1.0] and planes[0][1] == approx(5.0)
    assert _rows(res, "axes") == []


@pytest.mark.brep
def test_brep_cylinder_is_continuous() -> None:
    """A B-rep cylinder r 5 h 20 turns onto itself by any angle about z (order 0, scored on its tessellation within
    tol_mm + 2 x chord) and is mirror symmetric in every plane through the axis plus z = 10."""
    res = call("measure.symmetry", model="fixture:cylinder:kernel=brep", max_planes=3)
    axes = _rows(res, "axes")
    assert axes[0][0] == approx([0.0, 0.0, 1.0], abs=1e-9) and axes[0][2] == 0
    assert len(_rows(res, "planes")) == 3 and "any-angle axis" in res.summary
    assert res.accuracy["abs_mm"] == approx(0.01 + 2 * 0.01)


def test_tolerance_controls_acceptance() -> None:
    """The 10 x 20 x 30 box with a 2 x 2 x 0.05 bump on its top, off-centre: mirrored, the bump lands 0.05 off the
    surface, so with tol_mm 0.01 nothing is symmetric, while tol_mm 0.1 accepts the three planes with scores of
    0.05 (the centroid moves by the bump's 0.2 mm3 out of 6000: < 0.002)."""
    bumpy = m3d.Manifold.cube((10, 20, 30)).translate((-5, -10, 0)) + m3d.Manifold.cube((2, 2, 0.05)).translate(
        (2, 4, 30)
    )
    cad_for_ai.save(MeshModel.from_manifold(bumpy, feature="bumpy"), "bumpy")
    strict = call("measure.symmetry", model="bumpy")
    assert _rows(strict, "planes") == [] and _rows(strict, "axes") == []
    loose = call("measure.symmetry", model="bumpy", tol_mm=0.1)
    planes = _rows(loose, "planes")
    assert len(planes) == 3 and all(p[2] == approx(0.05, abs=0.002) for p in planes)


def test_principal_planes_come_first() -> None:
    """The mesh tube (a 72-gon, so every plane through its axis at a vertex or facet mirrors it): with the default
    max_planes 7 the list still holds the mid-height plane z = 10 (principal directions are tried first), and the
    axis z turns it onto itself by 2 pi / 72 at least."""
    res = call("measure.symmetry", model="fixture:tube")
    planes = _rows(res, "planes")
    assert len(planes) == 7 and any(p[0] == [0.0, 0.0, 1.0] and p[1] == approx(10.0) for p in planes)
    assert _rows(res, "axes")[0][0] == approx([0.0, 0.0, 1.0], abs=1e-9) and _rows(res, "axes")[0][2] in (0, 72)


def test_fine_polygon_orders() -> None:
    """Regular 60-, 67- and 72-gon prisms, r 20, 5 high: their sagittas r (1 - cos(pi / n)) = 0.027, 0.022, 0.019
    exceed tol 0.01, so the z axis is no any-angle axis, and its order is exactly n: a turn by 2 pi / 64 slips along
    the 60-gon's facets within tol once, but its multiples (k = 5: 28.1 deg, 4.1 deg past a vertex step) leave them.
    The 10 mm cube lists all 13 axes of its group: three 4-fold, four 3-fold and six 2-fold."""
    for n in (60, 67, 72):
        pts = [(20 * math.cos(2 * math.pi * k / n), 20 * math.sin(2 * math.pi * k / n)) for k in range(n)]
        prism = m3d.Manifold.extrude(m3d.CrossSection([pts]), 5)
        cad_for_ai.save(MeshModel.from_manifold(prism, feature="gon"), f"gon{n}")
        axes = _rows(call("measure.symmetry", model=f"gon{n}", max_planes=3), "axes")
        assert axes[0][0] == approx([0.0, 0.0, 1.0], abs=1e-9) and axes[0][2] == n
    cube = _rows(call("measure.symmetry", model="fixture:cube", max_planes=9), "axes")
    assert sorted(a[2] for a in cube) == [2] * 6 + [3] * 4 + [4] * 3
