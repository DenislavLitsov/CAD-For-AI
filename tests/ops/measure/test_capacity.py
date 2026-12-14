"""measure.capacity acceptance: an open cylindrical cup (inner r 29.2, inner height 50) on the
mesh (polygon-exact) and on the B-rep (133.932 ml), a notch 10 mm below the rim, the up direction, solids and sealed
voids that hold nothing, and two basins filled to the first spill."""

from __future__ import annotations

import math

import manifold3d as m3d
import numpy as np
import pytest

import cad_for_ai
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.ops.measure import capacity as _capacity  # noqa: F401 - registers measure.capacity
from cad_for_ai.testing import approx, call, envelope, polygon

N = 256  # segments of the mesh cups


def _cup() -> m3d.Manifold:
    """A cup: outer r 31.2, 52 high; inner r 29.2 from z = 2 to the rim at 52 (inner height 50), 256-gons."""
    return m3d.Manifold.cylinder(52, 31.2, 31.2, N) - m3d.Manifold.cylinder(60, 29.2, 29.2, N).translate((0, 0, 2))


def _save(solid: m3d.Manifold, name: str) -> str:
    cad_for_ai.save(MeshModel.from_manifold(solid, feature="cup"), name)
    return name


def test_cup_holds_133_932_ml() -> None:
    """The mesh cup holds its inner 256-gon prism up to the rim: 256/2 r^2 sin(2 pi / 256) x 50 = 133918.932 mm3
    (polygon-exact; the circle's pi r^2 50 = 133932.378 mm3 = 133.932 ml is 0.01 % more). The liquid is 50 deep
    (rim 52 minus floor 2) and spills at the rim (z = 52)."""
    res = call("measure.capacity", model=_save(_cup(), "cup"))
    exact = polygon(N).cylinder_mm3(29.2, 50.0)
    assert res.data["cavity_mm3"] == approx(exact, rel=1e-9)
    assert res.data["capacity_ml"] == approx(exact / 1000.0, rel=1e-9)
    assert res.data["capacity_ml"] == approx(math.pi * 29.2**2 * 50 / 1000.0, rel=2e-4)
    assert res.data["fill_height_mm"] == approx(50.0, abs=1e-9) and res.data["spill_at_mm"][2] == approx(52.0)
    assert res.method == "exact_mesh"


@pytest.mark.brep
def test_cup_brep_is_exact() -> None:
    """The same cup as a B-rep: the liquid volume comes from an exact cut of the shape: pi 29.2^2 50 = 133932.378
    mm3 = 133.932 ml."""
    from build123d import Align, Cylinder, Pos

    from cad_for_ai.kernel.brep import BrepModel

    al = (Align.CENTER, Align.CENTER, Align.MIN)
    shape = Cylinder(31.2, 52, align=al) - Pos(0, 0, 2) * Cylinder(29.2, 60, align=al)
    cad_for_ai.save(BrepModel.from_shape(shape, feature="cup"), "bcup")
    res = call("measure.capacity", model="bcup")
    assert res.data["capacity_ml"] == approx(math.pi * 29.2**2 * 50 / 1000.0, rel=1e-9)
    assert res.data["fill_height_mm"] == approx(50.0, abs=res.accuracy["abs_mm"]) and res.method == "exact_brep"


def test_notch_lowers_the_fill_height() -> None:
    """A notch cut through the wall from the rim down to z = 42 (10 below the rim): the cup now spills at the notch's
    floor, so fill_height_mm drops by 10, from 50 to 40, and the volume to the 256-gon prism 40 high; the spill
    point lies on the notch floor (z = 42, y = -3 .. 3)."""
    notched = _cup() - m3d.Manifold.cube((10, 6, 20)).translate((25, -3, 42))
    full = call("measure.capacity", model=_save(_cup(), "cup"))
    res = call("measure.capacity", model=_save(notched, "notched"))
    assert full.data["fill_height_mm"] - res.data["fill_height_mm"] == approx(10.0, abs=1e-9)
    assert res.data["cavity_mm3"] == approx(polygon(N).cylinder_mm3(29.2, 40.0), rel=1e-9)
    at = res.data["spill_at_mm"]
    assert at[2] == approx(42.0) and -3.0 - 1e-9 <= at[1] <= 3.0 + 1e-9 and at[0] > 25.0


def test_up_direction() -> None:
    """The cup turned so its opening faces +x (z -> x): filled along up = +x it holds the same 133918.932 mm3 and
    spills at x = 52; filled along +z (lying on its side) it holds nothing."""
    turn = np.array([[0.0, 0.0, 1.0, 0.0], [0.0, 1.0, 0.0, 0.0], [-1.0, 0.0, 0.0, 0.0]])
    name = _save(_cup().transform(turn), "sideways")
    res = call("measure.capacity", model=name, up="+x")
    assert res.data["cavity_mm3"] == approx(polygon(N).cylinder_mm3(29.2, 50.0), rel=1e-9)
    assert res.data["spill_at_mm"][0] == approx(52.0)
    assert call("measure.capacity", model=name, up=[0, 0, 1]).data["cavity_mm3"] == 0.0


def test_no_cavity_holds_nothing() -> None:
    """A solid box, a tube open at both ends and a closed box with a sealed 10 mm void hold nothing: the void is
    filled first (no liquid reaches it from above). Negative control: the same box with the void opened to the top
    holds 10 x 10 x 15 = 1500 mm3 (floor at z 5, rim at 20)."""
    for model in ("fixture:box", "fixture:tube"):
        assert call("measure.capacity", model=model).data["capacity_ml"] == 0.0
    sealed = m3d.Manifold.cube((20, 20, 20)) - m3d.Manifold.cube((10, 10, 10)).translate((5, 5, 5))
    res = call("measure.capacity", model=_save(sealed, "sealed"))
    assert res.data["cavity_mm3"] == 0.0 and res.data["spill_at_mm"] is None
    assert res.summary.startswith("holds no liquid")
    opened = m3d.Manifold.cube((20, 20, 20)) - m3d.Manifold.cube((10, 10, 20)).translate((5, 5, 5))
    assert call("measure.capacity", model=_save(opened, "opened")).data["cavity_mm3"] == approx(1500.0)


def test_two_basins_fill_to_the_first_spill() -> None:
    """Two trays in one model, both with a 10 x 10 well from z = 5: one 30 high, one 50. Filling raises one level
    until the first spill, at the lower rim (z = 30): both wells hold 10 x 10 x 25, 5000 mm3 = 5.000 ml in all,
    25 deep."""
    low = m3d.Manifold.cube((20, 20, 30)) - m3d.Manifold.cube((10, 10, 40)).translate((5, 5, 5))
    high = (m3d.Manifold.cube((20, 20, 50)) - m3d.Manifold.cube((10, 10, 60)).translate((5, 5, 5))).translate(
        (30, 0, 0)
    )
    res = call("measure.capacity", model=_save(low + high, "trays"))
    assert res.data["capacity_ml"] == approx(5.0) and res.data["fill_height_mm"] == approx(25.0)
    assert res.data["spill_at_mm"][2] == approx(30.0) and res.data["spill_at_mm"][0] < 20.0
    env = envelope("measure.capacity", model="trays")
    assert env["summary"] == "holds 5.000 ml, 25.000 mm deep; spills at (0.000, 0.000, 30.000)"


def test_wall_thinner_than_the_voxel_holds() -> None:
    """A bin of 64-gons, outer r 50 and inner r 49.6 from z = 0.4 up through the rim at 60: walls of 0.4 mm scanned
    with voxel_mm 1.0. The scan rasterises conservatively (a cell the wall touches is solid), so the walls hold and the
    bin is full to its rim: 64/2 x 49.6^2 sin(2 pi / 64) x (60 - 0.4) mm3 (polygon-exact), method exact."""
    outer = m3d.Manifold.cylinder(60, 50, 50, 64)
    inner = m3d.Manifold.cylinder(61, 49.6, 49.6, 64).translate((0, 0, 0.4))
    res = call("measure.capacity", model=_save(outer - inner, "bin"), voxel_mm=1.0)
    assert res.data["cavity_mm3"] == approx(polygon(64).cylinder_mm3(49.6, 59.6), rel=1e-9)
    assert res.data["fill_height_mm"] == approx(59.6, abs=1e-9) and res.method == "exact_mesh"


def test_leak_narrower_than_the_voxel() -> None:
    """A 40 x 40 x 32 tray with 2 mm walls and floor (inside 36 x 36 from z = 2) and a 0.3 x 0.3 mm hole through its
    +x wall spanning z 9.85..10.15. The hole is far below the default voxel (the wall 2 / 4 = 0.5), so the scan sees a
    closed tray, but the spill height is bisected on the exact solid: the liquid leaks out at the hole's bottom, so the
    tray holds 36 x 36 x (9.85 - 2) = 10173.600 mm3 = 10.174 ml, 7.85 deep, spilling at (38, 19.85, 9.85) (the
    hole's lowest inner corner). Without the hole it holds 36 x 36 x 30 = 38880 mm3 to its rim."""
    tray = m3d.Manifold.cube((40, 40, 32)) - m3d.Manifold.cube((36, 36, 31)).translate((2, 2, 2))
    hole = m3d.Manifold.cube((4, 0.3, 0.3)).translate((37, 19.85, 9.85))
    res = call("measure.capacity", model=_save(tray - hole, "leaky"))
    assert res.data["cavity_mm3"] == approx(36 * 36 * 7.85, rel=1e-9) and res.method == "exact_mesh"
    assert res.data["fill_height_mm"] == approx(7.85, abs=1e-9)
    assert res.data["spill_at_mm"] == approx([38.0, 19.85, 9.85], abs=1e-9)
    assert call("measure.capacity", model=_save(tray, "tight")).data["cavity_mm3"] == approx(36 * 36 * 30, rel=1e-9)
