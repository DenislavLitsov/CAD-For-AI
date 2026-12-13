"""Metamorphic properties of the measurement basics (ARCHITECTURE.md 8.9, 12.1): results are invariant under rigid
motion, and scaling by s scales lengths by s, areas by s^2, volumes by s^3 and inertia by s^5 (hypothesis)."""

from __future__ import annotations

import itertools
import math

import numpy as np
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import cad_for_ai
from cad_for_ai.ops.measure import area as _area  # noqa: F401 - registers the ops used below
from cad_for_ai.ops.measure import bbox as _bbox  # noqa: F401
from cad_for_ai.ops.measure import distance as _distance  # noqa: F401
from cad_for_ai.ops.measure import length as _length  # noqa: F401
from cad_for_ai.ops.measure import mass as _mass  # noqa: F401
from cad_for_ai.ops.measure import radius as _radius  # noqa: F401
from cad_for_ai.ops.measure import section as _section  # noqa: F401
from cad_for_ai.ops.measure import stability as _stability  # noqa: F401
from cad_for_ai.ops.measure import topology as _topology  # noqa: F401
from cad_for_ai.testing import approx, call

_RUN = settings(max_examples=6, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
_COUNTER = itertools.count()
_angles = st.tuples(*(st.floats(-math.pi, math.pi, allow_nan=False) for _ in range(3)))
_shift = st.tuples(*(st.floats(-50.0, 50.0, allow_nan=False) for _ in range(3)))


def _rotation(a: float, b: float, c: float) -> np.ndarray:
    ca, sa, cb, sb, cc, sc = math.cos(a), math.sin(a), math.cos(b), math.sin(b), math.cos(c), math.sin(c)
    rx = np.array([[1, 0, 0], [0, ca, -sa], [0, sa, ca]])
    ry = np.array([[cb, 0, sb], [0, 1, 0], [-sb, 0, cb]])
    rz = np.array([[cc, -sc, 0], [sc, cc, 0], [0, 0, 1]])
    return rz @ ry @ rx


def _rigid(angles: tuple[float, float, float], shift: tuple[float, float, float]) -> np.ndarray:
    m = np.eye(4)
    m[:3, :3] = _rotation(*angles)
    m[:3, 3] = shift
    return m


def _model() -> object:
    """The plate with two holes (named faces, holes, edges): asymmetric enough to expose frame mistakes."""
    from cad_for_ai.kernel.fixtures import get_fixture

    return get_fixture("plate_holes", n=2)[0]


@_RUN
@given(angles=_angles, shift=_shift)
def test_rigid_motion_invariance(angles: tuple[float, float, float], shift: tuple[float, float, float]) -> None:
    """Under a rigid motion M: mass, volume, principal moments, area, topology, hole radius, edge length, the
    distance between the hole walls and the section through a moved face plane are unchanged; the centre of mass
    moves with M; the oriented box keeps its sizes."""
    m4 = _rigid(angles, shift)
    base = _model()
    moved = base.transform(m4)
    k = next(_COUNTER)
    a_name, b_name = f"base{k}", f"moved{k}"
    cad_for_ai.save(base, a_name)
    cad_for_ai.save(moved, b_name)
    ma = call("measure.mass", model=base, density_g_cm3=1.0)
    mb = call("measure.mass", model=moved, density_g_cm3=1.0)
    assert mb.data["mass_g"] == approx(ma.data["mass_g"], rel=1e-9)
    assert mb.data["principal_g_mm2"] == approx(ma.data["principal_g_mm2"], rel=1e-9)
    com = m4[:3, :3] @ np.asarray(ma.data["com_mm"]) + m4[:3, 3]
    assert mb.data["com_mm"] == approx(com.tolist(), abs=1e-9)
    for op, key, ref in (
        ("measure.area", "area_mm2", "{}"),
        ("measure.radius", "radius_mm", "{}::hole.wall[1]"),
        ("measure.length", "length_mm", "{}::plate.top"),
    ):
        param = {"measure.area": "target", "measure.radius": "entity", "measure.length": "entity"}[op]
        va = call(op, **{param: ref.format(a_name)}).data[key]
        vb = call(op, **{param: ref.format(b_name)}).data[key]
        assert vb == approx(va, rel=1e-9, abs=1e-9)
    da = call("measure.distance", a=f"{a_name}::hole.wall[0]", b=f"{a_name}::hole.wall[1]").data["distance_mm"]
    db = call("measure.distance", a=f"{b_name}::hole.wall[0]", b=f"{b_name}::hole.wall[1]").data["distance_mm"]
    assert db == approx(da, rel=1e-9)
    sa = call("measure.section", model=a_name, plane="plane(plate.top)").data
    sb = call("measure.section", model=b_name, plane="plane(plate.top)").data
    assert sb["area_mm2"] == approx(sa["area_mm2"], rel=1e-9) and sb["j_mm4"] == approx(sa["j_mm4"], rel=1e-9)
    ta, tb = call("measure.topology", model=base).data, call("measure.topology", model=moved).data
    assert (ta["genus"], ta["euler"]) == (tb["genus"], tb["euler"])
    oa = sorted(call("measure.bbox", model=base, oriented=True).data["obb_size_mm"])
    ob = sorted(call("measure.bbox", model=moved, oriented=True).data["obb_size_mm"])
    assert ob == approx(oa, abs=1e-6)


@_RUN
@given(s=st.floats(0.2, 8.0, allow_nan=False))
def test_scaling_laws(s: float) -> None:
    """Scaling by s: lengths (radius, perimeter, distance, box) x s, areas x s^2, volume x s^3, inertia at a fixed
    density x s^5."""
    base = _model()
    m4 = np.diag([s, s, s, 1.0])
    scaled = base.transform(m4)
    k = next(_COUNTER)
    a_name, b_name = f"unit{k}", f"scaled{k}"
    cad_for_ai.save(base, a_name)
    cad_for_ai.save(scaled, b_name)
    ma = call("measure.mass", model=base, density_g_cm3=2.0).data
    mb = call("measure.mass", model=scaled, density_g_cm3=2.0).data
    assert mb["volume_mm3"] == approx(ma["volume_mm3"] * s**3, rel=1e-9)
    assert mb["principal_g_mm2"] == approx([x * s**5 for x in ma["principal_g_mm2"]], rel=1e-9)
    assert call("measure.area", target=b_name).data["area_mm2"] == approx(
        call("measure.area", target=a_name).data["area_mm2"] * s**2, rel=1e-9
    )
    ra = call("measure.radius", entity=f"{a_name}::hole.wall[0]").data["radius_mm"]
    assert call("measure.radius", entity=f"{b_name}::hole.wall[0]").data["radius_mm"] == approx(ra * s, rel=1e-9)
    pa = call("measure.length", entity=f"{a_name}::plate.top").data["perimeter_mm"]
    assert call("measure.length", entity=f"{b_name}::plate.top").data["perimeter_mm"] == approx(pa * s, rel=1e-9)
    da = call("measure.distance", a=f"{a_name}::hole.wall[0]", b=f"{a_name}::hole.wall[1]").data["distance_mm"]
    db = call("measure.distance", a=f"{b_name}::hole.wall[0]", b=f"{b_name}::hole.wall[1]").data["distance_mm"]
    assert db == approx(da * s, rel=1e-9)
    sa = call("measure.section", model=a_name, plane="plane(plate.top)").data
    sb = call("measure.section", model=b_name, plane="plane(plate.top)").data
    assert sb["area_mm2"] == approx(sa["area_mm2"] * s**2, rel=1e-9)
    assert sb["ixx_mm4"] == approx(sa["ixx_mm4"] * s**4, rel=1e-9)
    size_a = call("measure.bbox", model=base).data["size_mm"]
    assert call("measure.bbox", model=scaled).data["size_mm"] == approx([x * s for x in size_a], rel=1e-9)


# --- B-reps (exact paths: BRepGProp, BRepExtrema, exact boxes, sections, stand test) ---------------------------------

_POINT = np.array([30.0, 25.0, 20.0])  # a probe point outside every B-rep fixture used below


def _brep_moved(name: str, m4: np.ndarray) -> tuple[object, object]:
    """(B-rep fixture, the same fixture with its geometry moved or scaled by m4): BRepBuilderAPI_Transform with a
    copy, so the moved part has new surfaces and shares nothing with the original (its faces are renamed)."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.fixtures import get_fixture

    base = get_fixture(name, kernel="brep")[0]
    t = gp_Trsf()
    scale = float(np.cbrt(np.linalg.det(m4[:3, :3])))
    if abs(scale - 1.0) > 1e-12:
        t.SetScaleFactor(scale)
    else:
        t.SetValues(*[float(m4[r, c]) for r in range(3) for c in range(4)])
    return base, BrepModel.from_shape(BRepBuilderAPI_Transform(base.solid(), t, True).Shape(), feature=name)


def _point_ref(p: np.ndarray) -> str:
    return "point(" + ",".join(repr(float(x)) for x in p) + ")"


@pytest.mark.brep
@pytest.mark.parametrize("name", ["bracket", "cone", "cylinder"])
@pytest.mark.parametrize("seed", [3, 11])
def test_brep_rigid_motion_invariance(name: str, seed: int) -> None:
    """The exact B-rep paths under a rigid motion M (the geometry itself moved): mass, principal moments, area,
    genus, the hole or wall radius, the distance from a point P (from M P to the moved part), the oriented box
    (within its declared obb_size_mm band: the axes come from the tessellation) and the stand test with up = M z
    (within its declared abs_deg) are unchanged; the centre of mass moves with M."""
    rng = np.random.default_rng(seed)
    m4 = _rigid(tuple(rng.uniform(-math.pi, math.pi, 3)), tuple(rng.uniform(-40, 40, 3)))
    base, moved = _brep_moved(name, m4)
    rot = m4[:3, :3]
    ma = call("measure.mass", model=base, density_g_cm3=1.0)
    mb = call("measure.mass", model=moved, density_g_cm3=1.0)
    assert ma.method == mb.method == "exact_brep"
    assert mb.data["mass_g"] == approx(ma.data["mass_g"], rel=1e-9)
    assert mb.data["principal_g_mm2"] == approx(ma.data["principal_g_mm2"], rel=1e-9)
    assert mb.data["com_mm"] == approx((rot @ np.asarray(ma.data["com_mm"]) + m4[:3, 3]).tolist(), abs=1e-9)
    assert call("measure.topology", model=moved).data["genus"] == call("measure.topology", model=base).data["genus"]
    k = next(_COUNTER)
    cad_for_ai.save(base, f"bb{k}")
    cad_for_ai.save(moved, f"bm{k}")
    assert call("measure.area", target=f"bm{k}").data["area_mm2"] == approx(
        call("measure.area", target=f"bb{k}").data["area_mm2"], rel=1e-9
    )
    if name != "cone":
        ra = call("measure.radius", entity=f"bb{k}::face(type=cyl,r>4)").data["radius_mm"]
        assert call("measure.radius", entity=f"bm{k}::face(type=cyl,r>4)").data["radius_mm"] == approx(ra, rel=1e-9)
    da = call("measure.distance", a=_point_ref(_POINT), b=f"bb{k}").data["distance_mm"]
    db = call("measure.distance", a=_point_ref(rot @ _POINT + m4[:3, 3]), b=f"bm{k}").data["distance_mm"]
    assert db == approx(da, rel=1e-9)
    oa = call("measure.bbox", model=base, oriented=True)
    ob = call("measure.bbox", model=moved, oriented=True)
    band = oa.accuracy["obb_size_mm"] + ob.accuracy["obb_size_mm"]
    assert np.all(np.abs(np.sort(oa.data["obb_size_mm"]) - np.sort(ob.data["obb_size_mm"])) <= band)
    sa = call("measure.stability", model=base)
    sb = call("measure.stability", model=moved, up=(rot @ np.array([0.0, 0.0, 1.0])).tolist())
    assert sa.data["stable"] == sb.data["stable"]
    assert abs(sa.data["tip_angle_deg"] - sb.data["tip_angle_deg"]) <= sa.accuracy["abs_deg"] + sb.accuracy["abs_deg"]


@pytest.mark.brep
@pytest.mark.parametrize("name", ["bracket", "cone", "cylinder"])
@pytest.mark.parametrize("s", [0.4, 2.5])
def test_brep_scaling_laws(name: str, s: float) -> None:
    """The exact B-rep paths under scaling by s about the origin: volume x s^3, inertia at a fixed density x s^5,
    area x s^2, the radius and the box size x s, the distance from s P x s, the section at height s z0 (z0 at
    mid height) area x s^2 and ixx x s^4."""
    base, scaled = _brep_moved(name, np.diag([s, s, s, 1.0]))
    ma = call("measure.mass", model=base, density_g_cm3=2.0).data
    mb = call("measure.mass", model=scaled, density_g_cm3=2.0).data
    assert mb["volume_mm3"] == approx(ma["volume_mm3"] * s**3, rel=1e-9)
    assert mb["principal_g_mm2"] == approx([x * s**5 for x in ma["principal_g_mm2"]], rel=1e-9)
    size_a = call("measure.bbox", model=base).data["size_mm"]
    assert call("measure.bbox", model=scaled).data["size_mm"] == approx([x * s for x in size_a], rel=1e-9)
    k = next(_COUNTER)
    cad_for_ai.save(base, f"sb{k}")
    cad_for_ai.save(scaled, f"ss{k}")
    assert call("measure.area", target=f"ss{k}").data["area_mm2"] == approx(
        call("measure.area", target=f"sb{k}").data["area_mm2"] * s**2, rel=1e-9
    )
    if name != "cone":
        ra = call("measure.radius", entity=f"sb{k}::face(type=cyl,r>4)").data["radius_mm"]
        rb = call("measure.radius", entity=f"ss{k}::face(type=cyl,r>{4 * s})").data["radius_mm"]
        assert rb == approx(ra * s, rel=1e-9)
    da = call("measure.distance", a=_point_ref(_POINT), b=f"sb{k}").data["distance_mm"]
    db = call("measure.distance", a=_point_ref(_POINT * s), b=f"ss{k}").data["distance_mm"]
    assert db == approx(da * s, rel=1e-9)
    lo, hi = base.bbox()
    z0 = 0.5 * (lo[2] + hi[2])
    sa = call("measure.section", model=base, plane=f"plane:z={z0!r}").data
    sb = call("measure.section", model=scaled, plane=f"plane:z={z0 * s!r}").data
    assert sb["area_mm2"] == approx(sa["area_mm2"] * s**2, rel=1e-9)
    assert sb["ixx_mm4"] == approx(sa["ixx_mm4"] * s**4, rel=1e-9)
