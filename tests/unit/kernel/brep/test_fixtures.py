"""Base fixtures (ARCHITECTURE.md 4.15 and 8.1 "Fixtures"): every fixture's volume, area and centre of mass match
closed forms within 1e-9 relative (B-rep, measured with BRepGProp) or polygon-exact formulas (mesh, measured on the
triangles); fixture:cube is a mesh, fixture:cube:kernel=brep a B-rep; fixture:bracket is V 18544.2124, 11 faces,
27 edges.

Polygon-exact formulas used below, for a regular n-gon of circumradius r: area P(n, r) = n/2 r^2 sin(2 pi / n),
perimeter 2 n r sin(pi / n), apothem r cos(pi / n). A band between two parallel similar n-gons (areas A1, A2, height h)
is a prismatoid: V = h / 3 (A1 + A2 + sqrt(A1 A2)); its n trapezoids have parallel sides 2 r1 sin(pi/n),
2 r2 sin(pi/n) and slant sqrt(h^2 + (r1 - r2)^2 cos^2(pi/n)). The n x k polygonal torus (minor k-gon of circumradius
r at distance R) has V = n sin(2 pi / n) P(k, r) R (Pappus for a discrete revolution).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError

REL = 1e-9


def P(n: int, r: float) -> float:
    """Area of the regular n-gon of circumradius r."""
    return 0.5 * n * r * r * math.sin(2 * math.pi / n)


def band(n: int, r1: float, r2: float, h: float) -> tuple[float, float]:
    """(volume, lateral area) of the band between n-gons r1 and r2, h apart."""
    a1, a2 = P(n, r1), P(n, r2)
    vol = h / 3 * (a1 + a2 + math.sqrt(a1 * a2))
    slant = math.sqrt(h * h + (r1 - r2) ** 2 * math.cos(math.pi / n) ** 2)
    lateral = n * (r1 + r2) * math.sin(math.pi / n) * slant
    return vol, lateral


def mesh_props(model: Any) -> tuple[float, float, np.ndarray]:
    """(volume, area, centre of mass) of a mesh model from its triangles (divergence theorem)."""
    m = model.manifold.to_mesh64()
    v = np.asarray(m.vert_properties)[:, :3]
    t = np.asarray(m.tri_verts, dtype=np.int64)
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    dv = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6.0
    vol = float(dv.sum())
    com = ((a + b + c) / 4.0 * dv[:, None]).sum(axis=0) / vol
    area = float(0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1).sum())
    assert vol == pytest.approx(model.manifold.volume(), rel=1e-12)
    return vol, area, com


def brep_props(model: Any) -> tuple[float, float, np.ndarray]:
    """(volume, area, centre of mass) of a B-rep model's solid() with BRepGProp."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    vp, sp = GProp_GProps(), GProp_GProps()
    BRepGProp.VolumeProperties_s(model.solid(), vp)
    BRepGProp.SurfaceProperties_s(model.solid(), sp)
    c = vp.CentreOfMass()
    return float(vp.Mass()), float(sp.Mass()), np.array([c.X(), c.Y(), c.Z()])


def sagitta(r: float, tol: float = 0.01) -> int:
    """Smallest multiple of 4 (>= 8) with r (1 - cos(pi / n)) <= tol."""
    n = math.ceil(math.pi / math.acos(1 - tol / r))
    return max(8, 4 * math.ceil(n / 4))


# --- mesh fixtures: polygon-exact ------------------------------------------------------------------------------------


def _mesh_cases() -> dict[str, tuple[dict[str, Any], float, float, float]]:
    """name -> (params, V, A, com z) for the default mesh fixtures."""
    out: dict[str, tuple[dict[str, Any], float, float, float]] = {
        "cube": ({}, 1000.0, 600.0, 5.0),
        "box": ({}, 6000.0, 2 * (200 + 600 + 300), 15.0),
        "two_boxes": ({}, 2000.0, 1200.0, 5.0),
    }
    n = sagitta(5)  # cylinder r5 h20
    out["cylinder"] = ({}, P(n, 5) * 20, 2 * P(n, 5) + 2 * n * 5 * math.sin(math.pi / n) * 20, 10.0)
    out["cylinder_32"] = ({"segments": 32}, P(32, 5) * 20, 2 * P(32, 5) + 64 * 5 * math.sin(math.pi / 32) * 20, 10.0)
    n = sagitta(10)  # sphere r10 resting on z = 0: n around, n/2 bands
    vol = area = 0.0
    k = n // 2
    for j in range(k):
        t0, t1 = math.pi * j / k, math.pi * (j + 1) / k
        v, lat = band(n, 10 * math.sin(t0), 10 * math.sin(t1), 10 * (math.cos(t0) - math.cos(t1)))
        vol, area = vol + v, area + lat
    out["sphere"] = ({}, vol, area, 10.0)
    n = sagitta(10)  # cone r1 10, r2 0, h 20: an n-gon pyramid
    v, lat = band(n, 10, 0, 20)
    out["cone"] = ({}, v, P(n, 10) + lat, 20 / 4)
    n = sagitta(10)  # frustum r1 10, r2 4, h 20
    v, lat = band(n, 10, 4, 20)
    zc = 20 * (100 + 2 * 40 + 3 * 16) / (4 * (100 + 40 + 16))  # same as the circular frustum (similar polygons)
    out["cone_frustum"] = ({"r2_mm": 4}, v, P(n, 10) + P(n, 4) + lat, zc)
    n, kk = sagitta(25), sagitta(5)  # torus R20 r5
    vol = n * math.sin(2 * math.pi / n) * P(kk, 5) * 20
    area = 0.0
    for j in range(kk):
        a0, a1 = 2 * math.pi * j / kk - math.pi / 2, 2 * math.pi * (j + 1) / kk - math.pi / 2
        xa, za = 20 + 5 * math.cos(a0), 5 * math.sin(a0)
        xb, zb = 20 + 5 * math.cos(a1), 5 * math.sin(a1)
        h = math.sqrt((xa - xb) ** 2 * math.cos(math.pi / n) ** 2 + (za - zb) ** 2)
        area += n * (xa + xb) * math.sin(math.pi / n) * h
    out["torus"] = ({}, vol, area, 5.0)
    n = sagitta(10)  # tube od20 id16 h20
    out["tube"] = (
        {},
        (P(n, 10) - P(n, 8)) * 20,
        2 * (P(n, 10) - P(n, 8)) + 2 * n * (10 + 8) * math.sin(math.pi / n) * 20,
        10.0,
    )
    n = sagitta(10)  # hollow sphere ro10 ri8 resting on z = 0
    vol = area = 0.0
    k = n // 2
    for r in (10.0, 8.0):
        sign = 1 if r == 10.0 else -1
        for j in range(k):
            t0, t1 = math.pi * j / k, math.pi * (j + 1) / k
            v, lat = band(n, r * math.sin(t0), r * math.sin(t1), r * (math.cos(t0) - math.cos(t1)))
            vol, area = vol + sign * v, area + lat
    out["hollow_sphere"] = ({}, vol, area, 10.0)
    n = sagitta(5 / 2)  # plate_holes: 80 x 20 x 5 minus 4 n-gon prisms r 2.5
    out["plate_holes"] = (
        {},
        80 * 20 * 5 - 4 * P(n, 2.5) * 5,
        2 * (1600 - 4 * P(n, 2.5)) + 2 * 100 * 5 + 4 * 2 * n * 2.5 * math.sin(math.pi / n) * 5,
        2.5,
    )
    out["prism"] = ({}, P(64, 10) * 20, 2 * P(64, 10) + 128 * 10 * math.sin(math.pi / 64) * 20, 10.0)
    out["prism_6"] = (
        {"n": 6, "r_mm": 4, "h_mm": 3},
        P(6, 4) * 3,
        2 * P(6, 4) + 12 * 4 * math.sin(math.pi / 6) * 3,
        1.5,
    )
    n = sagitta(10)  # chamfer block 45 deg: band r 5 -> 10 over 5, then an n-gon prism r10 h10
    v1, lat1 = band(n, 5, 10, 5)
    z1 = 5 * (25 + 2 * 50 + 3 * 100) / (4 * (25 + 50 + 100))
    v2 = P(n, 10) * 10
    out["chamfer_block"] = (
        {},
        v1 + v2,
        P(n, 5) + lat1 + 2 * n * 10 * math.sin(math.pi / n) * 10 + P(n, 10),
        (v1 * z1 + v2 * 10) / (v1 + v2),
    )
    return out


MESH_CASES = _mesh_cases()


@pytest.mark.parametrize("case", sorted(MESH_CASES))
def test_mesh_fixture_is_polygon_exact(case: str) -> None:
    """Volume, area and centre-of-mass height of each mesh fixture equal the polygon-exact formula (module
    docstring) within 1e-9 relative; the fixture reports the same values; the mesh is a valid manifold."""
    from cad_for_ai.kernel.fixtures import get_fixture
    from cad_for_ai.kernel.mesh import MeshModel

    name = case.split("_")[0] if case not in ("two_boxes", "hollow_sphere", "plate_holes", "chamfer_block") else case
    params, vol, area, zc = MESH_CASES[case]
    model, exact = get_fixture(name, **params)
    assert isinstance(model, MeshModel)
    v, a, com = mesh_props(model)
    assert v == pytest.approx(vol, rel=REL)
    assert a == pytest.approx(area, rel=REL)
    assert com[2] == pytest.approx(zc, rel=REL)
    assert abs(com[0]) < 1e-9 * vol and abs(com[1]) < 1e-9 * vol
    assert exact["volume_mm3"] == pytest.approx(vol, rel=REL)
    assert exact["area_mm2"] == pytest.approx(area, rel=REL)
    assert exact["com_z_mm"] == pytest.approx(zc, rel=REL)
    assert len(model.label_groups()) == exact["faces"]
    lo, _hi = model.bbox()
    assert lo[2] == pytest.approx(0.0, abs=1e-12)  # every fixture rests on z = 0


def test_mesh_fixture_extras() -> None:
    """two_boxes: 2 bodies min_gap 0.5 apart; plate_holes genus 4; torus genus 1; the chamfer facets of a 12-segment
    block slope atan(tan 45 / cos(pi / 12)) = 45.99 deg (2.5 rule 3: read as 44.0 from vertical)."""
    from cad_for_ai.kernel.fixtures import get_fixture

    boxes, exact = get_fixture("two_boxes", gap_mm=0.5)
    parts = boxes.manifold.decompose()
    assert len(parts) == 2 and exact["bodies"] == 2
    assert parts[0].min_gap(parts[1], 5.0) == pytest.approx(0.5, rel=1e-12)
    plate, exact = get_fixture("plate_holes")
    assert plate.manifold.genus() == exact["genus"] == 4
    torus, _ = get_fixture("torus")
    assert torus.manifold.genus() == 1
    _block, exact = get_fixture("chamfer_block", segments=12)
    slope = math.degrees(math.atan(1 / math.cos(math.pi / 12)))
    assert exact["chamfer_angle_deg"] == pytest.approx(slope, rel=1e-12)
    assert 90 - slope == pytest.approx(44.0, abs=0.05)


# --- B-rep fixtures: closed forms ------------------------------------------------------------------------------------

PI = math.pi
BREP_CASES: dict[str, tuple[dict[str, Any], float, float, float, int, int]] = {
    # name: (params, V, A, com z, faces, edges)
    "cube": ({}, 1000.0, 600.0, 5.0, 6, 12),
    "box": ({}, 6000.0, 2200.0, 15.0, 6, 12),
    "cylinder": ({}, PI * 25 * 20, 2 * PI * 25 + 2 * PI * 5 * 20, 10.0, 3, 3),
    "sphere": ({}, 4 / 3 * PI * 1000, 4 * PI * 100, 10.0, 1, 1),
    "cone": ({}, PI * 20 / 3 * 100, PI * 100 + PI * 10 * math.sqrt(400 + 100), 5.0, 2, 2),
    "torus": ({}, 2 * PI**2 * 20 * 25, 4 * PI**2 * 20 * 5, 5.0, 1, 2),
    "tube": ({}, PI * (100 - 64) * 20, 2 * PI * (100 - 64) + 2 * PI * (10 + 8) * 20, 10.0, 4, 6),
    "hollow_sphere": ({}, 4 / 3 * PI * (1000 - 512), 4 * PI * (100 + 64), 10.0, 2, 2),
    "two_boxes": ({}, 2000.0, 1200.0, 5.0, 12, 24),
    "plate_holes": ({}, 8000 - 4 * PI * 6.25 * 5, 2 * (1600 - 4 * PI * 6.25) + 1000 + 4 * PI * 5 * 5, 2.5, 10, 24),
    "prism": ({}, P(64, 10) * 20, 2 * P(64, 10) + 128 * 10 * math.sin(PI / 64) * 20, 10.0, 66, 192),
    "bracket": ({}, 19072 - 168 * PI, 6240 + 70 * PI, 4.0, 11, 27),
}


def _chamfer_brep() -> tuple[float, float, float]:
    """Cone frustum r 5 -> 10 over hc = 5 tan 45 = 5, then a cylinder r 10, 10 high."""
    hc = 5.0
    v1 = PI * hc / 3 * (100 + 50 + 25)
    z1 = hc * (25 + 2 * 50 + 3 * 100) / (4 * (25 + 50 + 100))
    v2 = PI * 100 * 10
    area = PI * 25 + PI * 15 * 5 * math.sqrt(2) + 2 * PI * 10 * 10 + PI * 100
    return v1 + v2, area, (v1 * z1 + v2 * (hc + 5)) / (v1 + v2)


BREP_CASES["chamfer_block"] = ({}, *_chamfer_brep(), 4, 5)


@pytest.mark.brep
@pytest.mark.parametrize("name", sorted(BREP_CASES))
def test_brep_fixture_matches_closed_form(name: str) -> None:
    """Volume, area and centre-of-mass height (BRepGProp) within 1e-9 relative, face and edge counts exact."""
    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.fixtures import get_fixture

    params, vol, area, zc, faces, edges = BREP_CASES[name]
    model, exact = get_fixture(name, kernel="brep", **params)
    assert isinstance(model, BrepModel)
    v, a, com = brep_props(model)
    assert v == pytest.approx(vol, rel=REL)
    assert a == pytest.approx(area, rel=REL)
    assert com[2] == pytest.approx(zc, rel=REL)
    assert len(model.faces()) == faces == exact["faces"]
    assert len(model.edges()) == edges == exact["edges"]
    assert exact["volume_mm3"] == pytest.approx(vol, rel=REL)
    assert exact["area_mm2"] == pytest.approx(area, rel=REL)
    assert len(set(model.names.names())) == faces  # every face named, ~k pieces included
    assert len(set(model.edge_names())) == edges


@pytest.mark.brep
def test_bracket_fixture_values() -> None:
    """fixture:bracket (B-rep only, the default kernel): V = 19072 - 168 pi = 18544.2124, 11 faces, 27 edges, COM x
    = -3000 pi / V = -0.508233."""
    from cad_for_ai.kernel.fixtures import get_fixture

    model, exact = get_fixture("bracket")
    assert model.kind == "brep"
    v, _a, com = brep_props(model)
    assert round(v, 4) == 18544.2124
    assert com[0] == pytest.approx(-3000 * PI / (19072 - 168 * PI), rel=REL)
    assert round(com[0], 6) == -0.508233
    assert exact["faces"] == 11 and exact["edges"] == 27
    with pytest.raises(CadError) as err:
        get_fixture("bracket", kernel="mesh")
    assert err.value.code == "E_PARAM_RANGE" and err.value.retry == {"kernel": "brep"}


@pytest.mark.brep
def test_fixture_refs_select_the_kernel() -> None:
    """fixture:cube is a mesh and fixture:cube:kernel=brep a B-rep; ref parameters arrive as strings."""
    from cad_for_ai.core.refs import parse_model_ref
    from cad_for_ai.kernel.fixtures import get_fixture

    for text, kind in (("fixture:cube", "mesh"), ("fixture:cube:kernel=brep", "brep")):
        ref = parse_model_ref(text)
        assert ref.kind == "fixture"
        model, exact = get_fixture(ref.value, **dict(ref.params or {}))
        assert model.kind == kind
        assert exact["volume_mm3"] == 1000.0
    ref = parse_model_ref("fixture:tube:od_mm=20,id_mm=12,kernel=brep")
    model, exact = get_fixture(ref.value, **dict(ref.params or {}))
    assert exact["volume_mm3"] == pytest.approx(PI * (100 - 36) * 20, rel=REL)


def test_fixture_errors_and_registration() -> None:
    """Unknown fixtures, parameters and kernels give E_REF_NOT_FOUND, E_PARAM_UNKNOWN and E_PARAM_RANGE; a module
    registers its own fixtures with @fixture."""
    from cad_for_ai.kernel.fixtures import BASE_FIXTURES, FIXTURES, fixture, fixture_names, get_fixture

    assert set(BASE_FIXTURES) <= set(fixture_names())
    with pytest.raises(CadError) as err:
        get_fixture("cubee")
    assert err.value.code == "E_REF_NOT_FOUND" and "cube" in err.value.did_you_mean
    with pytest.raises(CadError) as err:
        get_fixture("cube", size=3)
    assert err.value.code == "E_PARAM_UNKNOWN"
    with pytest.raises(CadError) as err:
        get_fixture("cube", kernel="voxel")
    assert err.value.code == "E_PARAM_RANGE"
    with pytest.raises(CadError) as err:
        get_fixture("tube", od_mm=10, id_mm=12)
    assert err.value.code == "E_PARAM_RANGE"
    # sizes are floats whatever their default looks like (fixture:box:z_mm=20.1); counts (n, segments) are integers
    slab, exact = get_fixture("box", x_mm=10, y_mm=10, z_mm="20.1")
    assert exact["volume_mm3"] == pytest.approx(2010.0, rel=1e-12) and slab.bbox()[1][2] == pytest.approx(20.1)
    assert get_fixture("cylinder", r_mm=2.5, segments="16")[1]["segments"] == 16
    with pytest.raises(CadError) as err:
        get_fixture("prism", n=8.5)
    assert err.value.code == "E_PARAM_TYPE"

    @fixture("unit_test_block", kernels=("mesh",))
    def block(kernel: str, s_mm: float = 2) -> tuple[Any, dict[str, float]]:
        model, _ = get_fixture("cube", size_mm=s_mm)
        return model, {"volume_mm3": float(s_mm) ** 3}

    try:
        _model, exact = get_fixture("unit_test_block", s_mm="3")
        assert exact["volume_mm3"] == 27.0
        assert FIXTURES["unit_test_block"].module == __name__
    finally:
        FIXTURES.pop("unit_test_block", None)
