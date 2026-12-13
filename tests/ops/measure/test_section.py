"""measure.section acceptance (ARCHITECTURE.md 8.9): a 20 x 10 rectangle has ixx 1666.667 and iyy 6666.667, a
sphere's section at height z is pi (R^2 - z^2) (B-rep exact, mesh polygon-exact), a tube 12/8 has 20 pi = 62.832,
the bracket at mid height 2318.027, and the section comes back as a flat model."""

from __future__ import annotations

import math

import pytest

import cad_for_ai
from cad_for_ai.ops.measure import section as _section  # noqa: F401 - registers measure.section
from cad_for_ai.testing import approx, call, fixture_model


def _flat(res):
    out = res.models["section"]
    return cad_for_ai.load(out) if isinstance(out, str) else out


def test_rectangle_moments() -> None:
    """Section of a 20 (x) x 10 (y) box at z = 15: A = 200, ixx = b h^3 / 12 = 20 x 10^3 / 12 = 1666.667,
    iyy = h b^3 / 12 = 6666.667, ixy 0, i1 = ixx <= i2 = iyy, j = 8333.333, perimeter 60, width 10, centroid
    (0, 0, 15); one region, no hole."""
    res = call("measure.section", model="fixture:box:x_mm=20,y_mm=10,z_mm=30", plane="plane:z=15")
    d = res.data
    assert d["area_mm2"] == approx(200.0) and d["perimeter_mm"] == approx(60.0)
    assert d["ixx_mm4"] == approx(20 * 1000 / 12) and d["iyy_mm4"] == approx(10 * 8000 / 12)
    assert round(d["ixx_mm4"], 3) == 1666.667 and round(d["iyy_mm4"], 3) == 6666.667
    assert d["ixy_mm4"] == approx(0.0, abs=1e-9) and d["i1_mm4"] == approx(d["ixx_mm4"])
    assert d["j_mm4"] == approx(d["ixx_mm4"] + d["iyy_mm4"]) and d["min_width_mm"] == approx(10.0)
    assert d["centroid_mm"] == approx([0.0, 0.0, 15.0], abs=1e-12) and (d["regions"], d["holes"]) == (1, 0)


@pytest.mark.brep
@pytest.mark.parametrize("z", [3.0, 10.0, 16.5, 19.9])
def test_sphere_section_brep(z: float) -> None:
    """B-rep sphere r 10 centred at height 10: the section at height z is a disc of radius sqrt(R^2 - (z - 10)^2):
    area pi (R^2 - (z - 10)^2), second moment pi rho^4 / 4, perimeter 2 pi rho (exact arcs)."""
    res = call("measure.section", model="fixture:sphere:kernel=brep", plane=f"plane:z={z}")
    rho2 = 100 - (z - 10) ** 2
    assert res.data["area_mm2"] == approx(math.pi * rho2)
    assert res.data["ixx_mm4"] == approx(math.pi * rho2**2 / 4)
    assert res.data["perimeter_mm"] == approx(2 * math.pi * math.sqrt(rho2))


def test_sphere_section_mesh_polygon_exact() -> None:
    """The UV sphere (n segments, n/2 bands): between two rings the band's quads are planar trapezoids, so the
    section at height z is the regular n-gon whose circumradius is the rings' radii interpolated linearly in z:
    area n/2 rho^2 sin(2 pi / n)."""
    model, exact = fixture_model("sphere")
    n, r = int(exact["segments"]), 10.0
    k = n // 2
    z = 3.0
    rings = [(r * math.sin(math.pi * j / k), r - r * math.cos(math.pi * j / k)) for j in range(k + 1)]
    j = max(i for i in range(k) if rings[i][1] <= z)
    (xa, za), (xb, zb) = rings[j], rings[j + 1]
    rho = xa + (xb - xa) * (z - za) / (zb - za)
    res = call("measure.section", model=model, plane=f"plane:z={z}")
    assert res.data["area_mm2"] == approx(n / 2 * rho * rho * math.sin(2 * math.pi / n))


@pytest.mark.brep
def test_tube_and_bracket_exact() -> None:
    """Tube od 12 id 8 (B-rep): area pi (6^2 - 4^2) = 20 pi = 62.832, ixx = pi (6^4 - 4^4) / 4, perimeter
    2 pi (6 + 4), 1 region with 1 hole, width 12 (the outer circle, within 1e-5). Bracket at z = 4:
    2400 - 4 (4 - pi) - 25 pi = 2318.027."""
    tube = call("measure.section", model="fixture:tube:od_mm=12,id_mm=8,kernel=brep", plane="plane:z=10")
    assert tube.data["area_mm2"] == approx(20 * math.pi) and round(tube.data["area_mm2"], 3) == 62.832
    assert tube.data["ixx_mm4"] == approx(math.pi * (6**4 - 4**4) / 4)
    assert tube.data["perimeter_mm"] == approx(20 * math.pi)
    assert (tube.data["regions"], tube.data["holes"]) == (1, 1)
    assert tube.data["min_width_mm"] == approx(12.0, abs=tube.accuracy["min_width_mm"])
    flat = _flat(tube)
    types = sorted(e["type"] for e in flat.layers["SECTION"])
    assert types == ["circle", "circle"]
    bracket = call("measure.section", model="fixture:bracket", plane="plane:z=4")
    assert bracket.data["area_mm2"] == approx(2400 - 4 * (4 - math.pi) - 25 * math.pi)
    assert round(bracket.data["area_mm2"], 3) == 2318.027
    assert bracket.data["centroid_mm"][0] == approx(-3000 * math.pi / (19072 - 168 * math.pi), rel=1e-9)
    face = call("measure.section", model="fixture:bracket", plane="plane(plate.end)")
    assert face.data["area_mm2"] == approx(bracket.data["area_mm2"])


def test_mesh_polygon_exact_and_flat() -> None:
    """Mesh tube od 12 id 8 (n-gons of the sagitta rule for r 6): area n/2 sin(2 pi / n) (6^2 - 4^2); the flat
    model (layer SECTION, closed polylines in plane coordinates) has the same region area."""
    model, exact = fixture_model("tube", od_mm=12, id_mm=8)
    n = int(exact["segments"])
    res = call("measure.section", model=model, plane="plane:z=5")
    assert res.data["area_mm2"] == approx(n / 2 * math.sin(2 * math.pi / n) * (36 - 16))
    flat = _flat(res)
    assert flat.kind == "flat" and set(flat.layers) == {"SECTION"}
    assert flat.regions("SECTION").area == approx(res.data["area_mm2"], rel=1e-9)
    side = call("measure.section", model="fixture:box", plane="xz")
    assert side.data["area_mm2"] == approx(10 * 30) and side.data["centroid_mm"] == approx([0, 0, 15], abs=1e-12)


@pytest.mark.brep
def test_tilted_cylinder_ellipse_exact() -> None:
    """A cylinder r 5 tilted 30 deg about x, cut by z = 0: an ellipse with semi-axes a = 5 / cos 30 = 5.7735 (along
    y) and b = 5 (along x). Exact values: A = pi a b = 90.690, ixx = int y^2 dA = pi b a^3 / 4 = 755.750, iyy =
    pi a b^3 / 4 = 566.812, ixy 0, width 2 b = 10, perimeter = int_0^2pi sqrt(a^2 sin^2 t + b^2 cos^2 t) dt =
    33.8896 (adaptive quadrature to 1e-13, an independent integral). The section curves are ellipses, not arcs: the
    integrals come from the exact section faces, within the declared rel 1e-9 (a 0.01 mm polyline loses 2e-3)."""
    from build123d import Cylinder, Rot
    from scipy.integrate import quad

    from cad_for_ai.kernel.brep import BrepModel

    a, b = 5.0 / math.cos(math.radians(30.0)), 5.0
    model = BrepModel.from_shape(Rot(30, 0, 0) * Cylinder(5, 40), feature="rod")
    res = call("measure.section", model=model, plane="plane:z=0")
    d, rel = res.data, res.accuracy["rel"]
    assert res.method == "exact_brep" and rel <= 1e-9
    assert d["area_mm2"] == approx(math.pi * a * b, rel=10 * rel)
    assert d["ixx_mm4"] == approx(math.pi * b * a**3 / 4, rel=10 * rel)
    assert d["iyy_mm4"] == approx(math.pi * a * b**3 / 4, rel=10 * rel)
    assert abs(d["ixy_mm4"]) <= res.accuracy["abs_mm4"]
    perimeter = quad(lambda t: math.hypot(a * math.sin(t), b * math.cos(t)), 0.0, 2 * math.pi, epsabs=1e-13)[0]
    assert d["perimeter_mm"] == approx(perimeter, rel=10 * rel)
    assert abs(d["min_width_mm"] - 2 * b) <= res.accuracy["min_width_mm"]


@pytest.mark.brep
def test_width_band_and_empty_or_open() -> None:
    """Sphere r 10 (centre at z 10) at its equator: width 20 within the declared min_width_mm (2 x the 1e-5 mm
    sampling sagitta: an inscribed polygon narrows a width from both sides); the tangent plane z = 0 touches it in
    one point: no section region. A plane missing the bracket (z 0..8) is E_GEOM_EMPTY with a retry through the
    middle (plane:z=4), not an empty section; an open B-rep shell (a box without its top) has no section region:
    E_MODEL_INVALID."""
    from build123d import Box, Shell

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel.brep import BrepModel

    res = call("measure.section", model="fixture:sphere:kernel=brep", plane="plane:z=10")
    assert res.accuracy["min_width_mm"] == 2e-5
    assert abs(res.data["min_width_mm"] - 20.0) <= res.accuracy["min_width_mm"]
    with pytest.raises(CadError) as info:
        call("measure.section", model="fixture:sphere:kernel=brep", plane="plane:z=0")
    assert info.value.code == "E_GEOM_EMPTY"
    with pytest.raises(CadError) as info:
        call("measure.section", model="fixture:bracket", plane="plane:z=100")
    assert info.value.code == "E_GEOM_EMPTY" and info.value.param == "plane"
    assert info.value.retry == {"plane": "plane:z=4"} and "z 0..8" in info.value.msg
    faces = [f for f in Box(10, 10, 10).faces() if f.normal_at().Z < 0.5]
    shell = BrepModel.from_shape(Shell(faces), feature="tray")
    with pytest.raises(CadError) as info:
        call("measure.section", model=shell, plane="plane:z=0")
    assert info.value.code == "E_MODEL_INVALID"
