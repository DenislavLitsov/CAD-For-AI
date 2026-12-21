"""measure.draft acceptance: a 1 deg tapered box, a cone with half-angle 3 deg, vertical walls,
buckets and negative areas, and pull directions."""

from __future__ import annotations

import math

import numpy as np
import pytest

import cad_for_ai
from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.ops.measure import draft as _draft  # noqa: F401 - registers measure.draft
from cad_for_ai.testing import approx, call, envelope


def _frustum(name: str, half_mm: float, h_mm: float, taper_deg: float) -> str:
    """A square frustum: bottom 2a x 2a at z = 0, top 2b x 2b at z = h with b = a - h tan(taper), one label per face
    (side[+x] ... top, bottom), so every face fits a plane."""
    a, h = half_mm, h_mm
    b = a - h * math.tan(math.radians(taper_deg))
    verts = np.array(
        [[-a, -a, 0], [a, -a, 0], [a, a, 0], [-a, a, 0], [-b, -b, h], [b, -b, h], [b, b, h], [-b, b, h]], dtype=float
    )
    quads = {
        "bottom": (0, 3, 2, 1),
        "top": (4, 5, 6, 7),
        "side[-y]": (0, 1, 5, 4),
        "side[+x]": (1, 2, 6, 5),
        "side[+y]": (2, 3, 7, 6),
        "side[-x]": (3, 0, 4, 7),
    }
    tris, labels, names = [], [], {}
    for k, (role, (i, j, m, n)) in enumerate(quads.items(), start=1):
        tris += [(i, j, m), (i, m, n)]
        labels += [k, k]
        names[k] = f"{name}.{role}"
    from cad_for_ai.kernel.names import NameTable

    model = MeshModel.from_arrays(verts, np.array(tris), np.array(labels), NameTable(names), feature=name)
    cad_for_ai.save(model, name)
    return name


def test_tapered_box_one_degree() -> None:
    """A 20 x 20 box 10 high whose four sides lean in by 1 deg: each side's outward normal tilts up by 1 deg, so
    draft = 90 - angle(n, +z) = 1.000 (plane fits on the mesh: exact). With min_draft_deg 1 nothing lies below
    (|draft| < 1 is false at exactly 1); with 2 the four sides do."""
    name = _frustum("taper", 10.0, 10.0, 1.0)
    res = call("measure.draft", model=name, pull="+z", min_draft_deg=1.0)
    assert res.data["min_draft_deg"] == approx(1.0, abs=1e-9) and res.method == "exact_mesh"
    sides = [r for r in res.data["faces"]["rows"] if "side" in r[0]]
    assert len(sides) == 4 and all(r[1] == approx(1.0, abs=1e-9) for r in sides)
    assert res.data["area_below_mm2"] == 0.0
    b = 10.0 - 10.0 * math.tan(math.radians(1.0))
    side_area = 4 * (10.0 + b) * 10.0 / math.cos(math.radians(1.0))  # four trapezoids of slant height h / cos 1
    two = call("measure.draft", model=name, min_draft_deg=2.0)
    assert two.data["area_below_mm2"] == approx(side_area, rel=1e-9)


@pytest.mark.brep
def test_tapered_box_one_degree_brep() -> None:
    """The same taper made by build123d (extrude with taper 1): exact B-rep normals give 1.000."""
    from build123d import Rectangle, extrude

    from cad_for_ai.kernel.brep import BrepModel

    cad_for_ai.save(BrepModel.from_shape(extrude(Rectangle(20, 20), 10, taper=1), feature="tb"), "tb")
    res = call("measure.draft", model="tb")
    assert res.data["min_draft_deg"] == approx(1.0, abs=1e-6) and res.method == "exact_brep"


def test_cone_half_angle_three() -> None:
    """A cone frustum r1 10, h 20, r2 = 10 - 20 tan 3 deg: its side makes 3 deg with the axis, so its outward
    normal tilts up by 3 deg: draft 3.000 (the mesh side fits a cone: exact half angle)."""
    r2 = 10.0 - 20.0 * math.tan(math.radians(3.0))
    res = call("measure.draft", model=f"fixture:cone:r1_mm=10,r2_mm={r2!r},h_mm=20")
    assert res.data["min_draft_deg"] == approx(3.0, abs=1e-6)


@pytest.mark.brep
def test_cone_half_angle_three_brep() -> None:
    """The B-rep cone frustum: 3.000 from the exact cone normals."""
    r2 = 10.0 - 20.0 * math.tan(math.radians(3.0))
    res = call("measure.draft", model=f"fixture:cone:kernel=brep,r1_mm=10,r2_mm={r2!r},h_mm=20")
    assert res.data["min_draft_deg"] == approx(3.0, abs=1e-6) and res.method == "exact_brep"


def test_vertical_wall_is_zero() -> None:
    """A 10 x 20 x 30 box pulled along +z: its four walls are parallel to the pull: draft 0, and
    2 (10 + 20) 30 = 1800 mm2 lie below 1 deg."""
    res = call("measure.draft", model="fixture:box")
    assert res.data["min_draft_deg"] == 0.0 and res.data["area_below_mm2"] == approx(1800.0)
    assert res.data["faces"]["rows"][0][1:3] == [0.0, 0.0]
    assert envelope("measure.draft", model="fixture:box")["summary"].startswith("min draft 0.000 deg at box.side")


def test_buckets_and_negative_area() -> None:
    """The box pulled along +z: buckets [-90,-45) bottom 10 x 20 = 200 (draft -90; the first bucket includes -90),
    [0,1) the walls 1800, [45,90] the top 200; the others 0. negative_area_mm2 (draft <= -1) is the bottom, 200."""
    res = call("measure.draft", model="fixture:box", min_draft_deg=1.0)
    rows = res.data["buckets"]["rows"]
    assert [r[0] for r in rows] == [[-90, -45], [-45, -10], [-10, -1], [-1, 0], [0, 1], [1, 10], [10, 45], [45, 90]]
    assert [r[1] for r in rows] == approx([200, 0, 0, 0, 1800, 0, 0, 200])
    assert res.data["negative_area_mm2"] == approx(200.0)
    faces = {r[0]: r[1:] for r in res.data["faces"]["rows"]}
    assert faces["box.top"] == approx([90, 90, 200]) and faces["box.bottom"] == approx([-90, -90, 200])


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
def test_zero_draft_still_has_nonnegative_area(kernel):
    part = f"fixture:box:kernel={kernel}"
    d = call("measure.draft", model=part, min_draft_deg=0).data
    assert d["area_below_mm2"] == 0
    assert sum(row[1] for row in d["buckets"]["rows"]) == approx(2200)
    with pytest.raises(CadError) as err:
        call("measure.draft", model=part, min_draft_deg=91)
    assert err.value.code == "E_PARAM_RANGE"


def test_pull_direction_tokens() -> None:
    """Pull +x on the 10 x 20 x 30 box: side[+x] (20 x 30) faces the pull (+90), side[-x] faces away (-90): below
    1 deg lie the top, bottom and the y sides, 2 (10 x 20) + 2 (10 x 30) = 1000; negative 600. A vector [0, 0, 1]
    equals +z; a zero vector is a range error."""
    res = call("measure.draft", model="fixture:box", pull="+x")
    assert res.data["area_below_mm2"] == approx(1000.0) and res.data["negative_area_mm2"] == approx(600.0)
    vec = call("measure.draft", model="fixture:box", pull=[0, 0, 1])
    assert vec.data == call("measure.draft", model="fixture:box", pull="+z").data
    down = call("measure.draft", model="fixture:box", pull="-z")
    assert {r[0]: r[1] for r in down.data["faces"]["rows"]}["box.top"] == approx(-90.0)
    with pytest.raises(CadError) as info:
        call("measure.draft", model="fixture:box", pull=[0, 0, 0])
    assert info.value.code in ("E_PARAM_RANGE", "E_PARAM_TYPE") and info.value.param == "pull"


@pytest.mark.brep
def test_sphere_reaches_zero_draft_brep() -> None:
    """The B-rep sphere r 10 pulled along +z: its normal sweeps from -z to +z, so its draft range is [-90, 90] (the
    poles are critical points of n . pull) and it crosses 0 on the equator: min_draft_deg 0. Below 1 deg lies the band
    |latitude| < 1 deg: 4 pi R^2 sin(1 deg) = 21.931 mm2 (zone area 2 pi R h, h = 2 R sin 1 deg). The torus R 20, r 5
    has two such bands (outer and inner equator): 2 pi r (2 R + 2 r) sin(1 deg) + 2 pi r (2 R - 2 r) sin(1 deg) over
    the band angles, i.e. 2 pi r (R 2 dv + r 2 sin 1 deg) + 2 pi r (R 2 dv - r 2 sin 1 deg) with dv = 1 deg in rad
    = 43.864 mm2. Areas within the declared relative accuracy (the tessellation's area scaling), angles exact."""
    res = call("measure.draft", model="fixture:sphere:kernel=brep", pull="+z", min_draft_deg=1.0)
    assert res.method == "exact_brep" and res.accuracy["abs_deg"] == approx(1e-6)
    assert res.data["min_draft_deg"] == 0.0
    assert res.data["faces"]["rows"][0][1:3] == approx([-90.0, 90.0], abs=1e-6)
    band = 4.0 * math.pi * 100.0 * math.sin(math.radians(1.0))
    assert res.data["area_below_mm2"] == approx(band, rel=res.accuracy["rel"])
    torus = call("measure.draft", model="fixture:torus:kernel=brep", pull="+z", min_draft_deg=1.0)
    dv = math.radians(1.0)
    exact = 2 * math.pi * 5 * (20 * 2 * dv + 5 * 2 * math.sin(dv)) + 2 * math.pi * 5 * (
        20 * 2 * dv - 5 * 2 * math.sin(dv)
    )
    assert torus.data["min_draft_deg"] == 0.0 and torus.data["area_below_mm2"] == approx(
        exact, rel=torus.accuracy["rel"]
    )


@pytest.mark.brep
def test_horizontal_cylinder_and_mesh_sphere() -> None:
    """A B-rep cylinder r 5, 20 long, lying along x, pulled along +z: its side's normals turn all the way round, so
    its row reads [-90, 90] (the rulings facing up and down are critical) and its sides are vertical walls: draft 0.
    Below 1 deg: both end caps (vertical, 2 pi 5^2 = 157.080) plus the side where |cos u| < sin 1 deg, 4 deg of the
    360: 4/360 x 2 pi 5 x 20 = 6.981, together 164.061 mm2; negative (<= -1 deg): 178/360 of the side = 310.669 mm2.
    The mesh sphere (fitted, exact_mesh) reaches 0 too, its row [-90, 90] (the poles lie on its polar facets)."""
    from build123d import Cylinder, Rot

    from cad_for_ai.kernel.brep import BrepModel

    cad_for_ai.save(BrepModel.from_shape(Rot(0, 90, 0) * Cylinder(5, 20), feature="pin"), "pin")
    res = call("measure.draft", model="pin", pull="+z", min_draft_deg=1.0)
    rows = {r[0]: r[1:3] for r in res.data["faces"]["rows"]}
    assert sorted(rows.values()) == [approx([-90.0, 90.0]), [0.0, 0.0], [0.0, 0.0]]
    side = 2 * math.pi * 5 * 20
    rel = res.accuracy["rel"]
    assert res.data["min_draft_deg"] == 0.0
    assert res.data["area_below_mm2"] == approx(2 * math.pi * 25 + side * 4 / 360, rel=rel)
    assert res.data["negative_area_mm2"] == approx(side * 178 / 360, rel=rel)
    mesh = call("measure.draft", model="fixture:sphere", pull="+z")
    assert mesh.method == "exact_mesh" and mesh.data["min_draft_deg"] == 0.0
    assert mesh.data["faces"]["rows"][0][1:3] == approx([-90.0, 90.0], abs=1e-9)
