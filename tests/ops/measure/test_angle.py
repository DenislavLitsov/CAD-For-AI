"""measure.angle acceptance (ARCHITECTURE.md 8.9): a 45 deg chamfer reads 45.000 on the B-rep (exact normals), a
conical chamfer on both kernels (exact fits, never raw facets: 2.5 rule 3), the conventions, varying angles."""

from __future__ import annotations

import math

import pytest

import cad_for_ai
from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.measure import angle as _angle  # noqa: F401 - registers measure.angle
from cad_for_ai.testing import approx, call


@pytest.mark.brep
def test_box_chamfer_brep() -> None:
    """A 20 mm box with one top edge chamfered 3 x 3: the chamfer face's normal (1, 0, 1)/sqrt 2 is 45.000 deg from
    the top face's and the side face's; supplement 135 (the interior angle). A 3 x sqrt(3) chamfer has its normal
    along (d2, 0, d1): atan(sqrt 3 / 3) = 30 deg from one face and 60 deg from the other."""
    from build123d import Axis, Box, chamfer

    box = Box(20, 20, 20)
    edge = box.edges().filter_by(Axis.Y).sort_by(Axis.Z)[-1:].sort_by(Axis.X)[-1]
    cad_for_ai.save(chamfer(edge, 3), "cb")
    res = call("measure.angle", a="cb::face(normal=[1,0,1])", b="cb::face(normal=+z)")
    assert res.data["angle_deg"] == approx(45.0, abs=1e-9) and res.data["supplement_deg"] == approx(135.0)
    assert res.method == "exact_brep" and "fit_rms_mm" not in res.data
    assert call("measure.angle", a="cb::face(normal=[1,0,1])", b="cb::face(normal=+x)").data["angle_deg"] == approx(
        45.0
    )
    box = Box(20, 20, 20)
    edge = box.edges().filter_by(Axis.Y).sort_by(Axis.Z)[-1:].sort_by(Axis.X)[-1]
    cad_for_ai.save(chamfer(edge, 3, math.sqrt(3)), "cb2")
    sel = "cb2::face(type=plane,x>8,z>8,area<200)"
    top = call("measure.angle", a=sel, b="+z").data["angle_deg"]
    side = call("measure.angle", a=sel, b="+x").data["angle_deg"]
    assert sorted([top, side]) == approx([30.0, 60.0], abs=1e-9)


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
@pytest.mark.parametrize("angle_deg", [45.0, 30.0])
def test_chamfer_cone_both_kernels(kernel: str, angle_deg: float) -> None:
    """fixture:chamfer_block: the cone's surface makes angle_deg with the bed, so its outward normal is angle_deg
    from the bottom face's (0, 0, -1) on the B-rep (exact) and on the mesh, whose cone fit through the vertices is
    exact (the facets alone would read atan(tan a / cos(pi / n)), 2.5 rule 3)."""
    ref = f"fixture:chamfer_block:kernel={kernel},angle_deg={angle_deg:g}"
    res = call("measure.angle", a=f"{ref}::chamfer_block.chamfer", b=f"{ref}::chamfer_block.bottom")
    tol = 1e-9 if kernel == "brep" else max(res.accuracy.get("abs_deg", 0.0), 1e-9)
    assert res.data["angle_deg"] == approx(angle_deg, abs=tol)
    assert call("measure.angle", a=f"{ref}::chamfer_block.chamfer", b="-z").data["angle_deg"] == approx(
        angle_deg, abs=tol
    )


def test_conventions() -> None:
    """Planar faces by outward normals (0..180): side vs top 90, top vs bottom 180, top vs +z 0; lines have no sign
    (0..90): two opposite cube edges 0; an axis along a face's normal 0; plane constructs are normals."""
    cube = "fixture:cube"
    assert call("measure.angle", a=f"{cube}::cube.side[+x]", b=f"{cube}::cube.top").data["angle_deg"] == approx(90.0)
    assert call("measure.angle", a=f"{cube}::cube.top", b=f"{cube}::cube.bottom").data["angle_deg"] == approx(180.0)
    assert call("measure.angle", a=f"{cube}::cube.top", b="+z").data["angle_deg"] == approx(0.0, abs=1e-12)
    edges = call("measure.angle", a=f"{cube}::cube.side[+x]^cube.top", b=f"{cube}::cube.bottom^cube.side[-x]")
    assert edges.data["angle_deg"] == approx(0.0, abs=1e-9)
    holes = "fixture:plate_holes"
    res = call("measure.angle", a=f"{holes}::axis(hole.wall[0])", b=f"{holes}::plate.top")
    assert res.data["angle_deg"] == approx(0.0, abs=1e-6)
    assert call("measure.angle", a="plane:z=5", b=f"{cube}::cube.top").data["angle_deg"] == approx(0.0, abs=1e-12)
    wall = call("measure.angle", a="fixture:cylinder::cylinder.wall", b="+z")
    assert wall.data["angle_deg"] == approx(90.0, abs=1e-6)


def test_varying_angle_is_an_error() -> None:
    """A cylinder's normal against a direction off its axis, a sphere, a whole body, two faces: E_PARAM_TYPE /
    E_REF_AMBIGUOUS with a fix."""
    for a, b, code in (
        ("fixture:cylinder::cylinder.wall", "+x", "E_PARAM_TYPE"),
        ("fixture:sphere::sphere.surface", "+z", "E_PARAM_TYPE"),
        ("fixture:cube", "+z", "E_PARAM_TYPE"),
        ("fixture:cube::faces(normal=+z)+cube.side[+x]", "+z", "E_REF_AMBIGUOUS"),
    ):
        with pytest.raises(CadError) as info:
            call("measure.angle", a=a, b=b)
        assert info.value.code == code and info.value.fix and info.value.param == "a"


def test_curved_face_error_retries_its_axis() -> None:
    """A cylinder wall has no single angle against +x: E_PARAM_TYPE names param a and retries with its axis, which
    is perpendicular to +x: 90 deg."""
    with pytest.raises(CadError) as info:
        call("measure.angle", a="fixture:cylinder::cylinder.wall", b="+x")
    err = info.value
    assert err.param == "a" and err.retry == {"a": "fixture:cylinder::axis(cylinder.wall)"}
    assert call("measure.angle", **{**err.retry, "b": "+x"}).data["angle_deg"] == approx(90.0, abs=1e-6)
