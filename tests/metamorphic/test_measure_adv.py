"""Metamorphic properties of the advanced measurements: rigid-motion invariance,
scaling laws (thickness and gaps scale by s, curvature by 1/s, areas by s^2, capacity by s^3), and the symmetry of
clearance and deviation in their two operands (hypothesis)."""

from __future__ import annotations

import itertools
import math

import manifold3d as m3d
import numpy as np
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import cad_for_ai
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.ops.measure import capacity as _capacity  # noqa: F401 - registers the ops used below
from cad_for_ai.ops.measure import clearance as _clearance  # noqa: F401
from cad_for_ai.ops.measure import curvature as _curvature  # noqa: F401
from cad_for_ai.ops.measure import deviation as _deviation  # noqa: F401
from cad_for_ai.ops.measure import draft as _draft  # noqa: F401
from cad_for_ai.ops.measure import features as _features  # noqa: F401
from cad_for_ai.ops.measure import silhouette as _silhouette  # noqa: F401
from cad_for_ai.ops.measure import symmetry as _symmetry  # noqa: F401
from cad_for_ai.ops.measure import thickness as _thickness  # noqa: F401
from cad_for_ai.testing import approx, call, fixture_model

_RUN = settings(max_examples=4, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
_COUNTER = itertools.count()
_angles = st.tuples(*(st.floats(-math.pi, math.pi, allow_nan=False) for _ in range(3)))
_shift = st.tuples(*(st.floats(-50.0, 50.0, allow_nan=False) for _ in range(3)))


def _rotation(a: float, b: float, c: float) -> np.ndarray:
    ca, sa, cb, sb, cc, sc = math.cos(a), math.sin(a), math.cos(b), math.sin(b), math.cos(c), math.sin(c)
    rx = np.array([[1, 0, 0], [0, ca, -sa], [0, sa, ca]])
    ry = np.array([[cb, 0, sb], [0, 1, 0], [-sb, 0, cb]])
    rz = np.array([[cc, -sc, 0], [sc, cc, 0], [0, 0, 1]])
    return rz @ ry @ rx


def _save(model: MeshModel, stem: str) -> str:
    name = f"{stem}{next(_COUNTER)}"
    cad_for_ai.save(model, name)
    return name


def _moved(model: MeshModel, rot: np.ndarray, shift: tuple[float, float, float], stem: str) -> str:
    m4 = np.eye(4)
    m4[:3, :3] = rot
    m4[:3, 3] = shift
    return _save(model.transform(m4), stem)


def _scaled(model: MeshModel, s: float, stem: str) -> str:
    return _save(model.transform(np.diag([s, s, s, 1.0])), stem)


@_RUN
@given(angles=_angles, shift=_shift)
def test_rigid_motion_invariance(angles: tuple[float, float, float], shift: tuple[float, float, float]) -> None:
    """Moved rigidly (rotation R, shift t), the plate with two d5 holes keeps its thinnest wall (5, the plate),
    its holes (2 x d 5), its draft against the rotated pull R z and its three mirror planes; the cup keeps its
    capacity filled along R z."""
    rot = _rotation(*angles)
    plate, _ = fixture_model("plate_holes", n=2)
    name = _moved(plate, rot, shift, "plate")
    assert call("measure.thickness", model=name, samples=1500).data["min_mm"] == approx(5.0, abs=1e-6)
    holes = call("measure.features", model=name, kinds=["holes"]).data["holes"]["rows"]
    assert len(holes) == 2 and all(r[1] == approx(5.0, abs=1e-6) for r in holes)
    pull = [float(x) for x in rot @ np.array([0.0, 0.0, 1.0])]
    draft = call("measure.draft", model=name, pull=pull)
    assert draft.data["area_below_mm2"] == approx(
        call("measure.draft", model="fixture:plate_holes:n=2").data["area_below_mm2"], rel=1e-6
    )
    assert len(call("measure.symmetry", model=name).data["planes"]["rows"]) == 3
    cup = m3d.Manifold.cylinder(12, 8, 8, 64) - m3d.Manifold.cylinder(20, 6, 6, 64).translate((0, 0, 2))
    held = call("measure.capacity", model=_save(MeshModel.from_manifold(cup, feature="cup"), "cup")).data["cavity_mm3"]
    moved_cup = _moved(MeshModel.from_manifold(cup, feature="cup"), rot, shift, "cup")
    assert call("measure.capacity", model=moved_cup, up=pull).data["cavity_mm3"] == approx(held, rel=1e-6)


@_RUN
@given(s=st.floats(0.25, 4.0, allow_nan=False))
def test_scaling_laws(s: float) -> None:
    """Scaled by s: the plate's thinnest wall 5 s and its holes d 5 s; the sphere's curvature 1 / (10 s); the
    silhouette area of the box 200 s^2; the cup's capacity V s^3; the two_boxes gap 0.5 s."""
    plate, _ = fixture_model("plate_holes", n=2)
    name = _scaled(plate, s, "plate")
    assert call("measure.thickness", model=name, samples=1500).data["min_mm"] == approx(5.0 * s, rel=1e-9)
    holes = call("measure.features", model=name, kinds=["holes"]).data["holes"]["rows"]
    assert all(r[1] == approx(5.0 * s, rel=1e-9) for r in holes)
    sphere, _ = fixture_model("sphere")
    k1 = call("measure.curvature", target=_scaled(sphere, s, "sphere")).data["k1_per_mm"]
    assert k1 == approx(0.1 / s, rel=1e-6)
    box, _ = fixture_model("box")
    assert call("measure.silhouette", model=_scaled(box, s, "box")).data["area_mm2"] == approx(200.0 * s * s, rel=1e-9)
    cup = MeshModel.from_manifold(
        m3d.Manifold.cylinder(12, 8, 8, 64) - m3d.Manifold.cylinder(20, 6, 6, 64).translate((0, 0, 2)), feature="cup"
    )
    v1 = call("measure.capacity", model=_save(cup, "cup")).data["cavity_mm3"]
    assert call("measure.capacity", model=_scaled(cup, s, "cup")).data["cavity_mm3"] == approx(v1 * s**3, rel=1e-6)
    two, _ = fixture_model("two_boxes")
    pair = _scaled(two, s, "two")
    gap = call("measure.clearance", a=f"{pair}::bodies(nth=0)", b=f"{pair}::bodies(nth=1)")
    assert gap.data["min_gap_mm"] == approx(0.5 * s, rel=1e-9)


@_RUN
@given(dx=st.floats(0.1, 3.0, allow_nan=False), dz=st.floats(-2.0, 2.0, allow_nan=False))
def test_clearance_and_deviation_are_symmetric(dx: float, dz: float) -> None:
    """Two 10 mm cubes, the second moved by (10 + dx, 0, dz): clearance(a, b) = clearance(b, a) = dx (the facing
    sides overlap in y and z); the Hausdorff distance between a cube and its copy shifted by dx / 10 is dx / 10 both
    ways (every point of one surface is at most the shift from the other)."""
    a = _save(MeshModel.from_manifold(m3d.Manifold.cube((10, 10, 10)), feature="a", roles_by_normal=True), "a")
    moved = m3d.Manifold.cube((10, 10, 10)).translate((10 + dx, 0, dz))
    b = _save(MeshModel.from_manifold(moved, feature="b", roles_by_normal=True), "b")
    ab = call("measure.clearance", a=a, b=b).data["min_gap_mm"]
    ba = call("measure.clearance", a=b, b=a).data["min_gap_mm"]
    assert ab == approx(dx, rel=1e-9) and ba == approx(dx, rel=1e-9)
    near = _save(MeshModel.from_manifold(m3d.Manifold.cube((10, 10, 10)).translate((dx / 10, 0, 0)), feature="c"), "c")
    d1 = call("measure.deviation", a=a, b=near, samples=3000).data
    d2 = call("measure.deviation", a=near, b=a, samples=3000).data
    assert d1["hausdorff_mm"] == approx(d2["hausdorff_mm"], rel=1e-9) == approx(dx / 10, rel=1e-9)
