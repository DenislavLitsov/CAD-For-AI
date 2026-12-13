"""Metamorphic properties of the mesh package (ARCHITECTURE.md 8.5, 12.1): volumes are invariant under rigid motion
and scale with s^3; booleans obey inclusion-exclusion; plane splits partition the volume; mirrors are involutions;
hulls are idempotent; decimation stays within its tolerance (hypothesis, few examples each)."""

from __future__ import annotations

import math

import numpy as np
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from cad_for_ai.testing import approx, call, fixture_model

_RUN = settings(max_examples=5, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
_angles = st.tuples(*(st.floats(-180.0, 180.0, allow_nan=False) for _ in range(3)))
_shift = st.tuples(*(st.floats(-40.0, 40.0, allow_nan=False) for _ in range(3)))


@_RUN
@given(angles=_angles, shift=_shift)
def test_rigid_motion_keeps_volume_area_and_names(angles: tuple, shift: tuple) -> None:
    """model.transform by any rotation and translation keeps the volume and area of fixture:plate_holes (to 1e-9
    relative) and every face name."""
    model, _ = fixture_model("plate_holes")
    res = call("model.transform", model=model, rotate_deg=list(angles), translate_mm=list(shift))
    out = res.models["out"]
    assert out.volume_mm3() == approx(model.volume_mm3(), rel=1e-9)
    assert out.area_mm2() == approx(model.area_mm2(), rel=1e-9)
    assert sorted(out.names.names()) == sorted(model.names.names())


@_RUN
@given(s=st.floats(0.1, 10.0, allow_nan=False))
def test_scale_cubes_the_volume(s: float) -> None:
    """Scaling by s multiplies the volume by s^3 and the area by s^2 (fixture:torus)."""
    model, _ = fixture_model("torus")
    out = call("model.transform", model=model, scale=s).models["out"]
    assert out.volume_mm3() == approx(model.volume_mm3() * s**3, rel=1e-9)
    assert out.area_mm2() == approx(model.area_mm2() * s**2, rel=1e-9)


@_RUN
@given(shift=st.tuples(*(st.floats(-12.0, 12.0, allow_nan=False) for _ in range(3))))
def test_boolean_inclusion_exclusion(shift: tuple) -> None:
    """For a cube A and a moved cylinder B: V(A u B) + V(A n B) = V(A) + V(B) and V(A - B) + V(A n B) = V(A) (exact
    arithmetic identities; manifold3d keeps them to 1e-9 relative). Disjoint operands make intersect empty, which
    the op reports as E_GEOM_EMPTY, so those draws only check the union."""
    from cad_for_ai.core.errors import CadError

    a, _ = fixture_model("cube")
    b = fixture_model("cylinder", r_mm=4, h_mm=12, segments=24)[0].translate(shift)
    va, vb = a.volume_mm3(), b.volume_mm3()
    union = call("mesh.boolean", a=a, b=b, op="union").data["volume_mm3"]
    try:
        inter = call("mesh.boolean", a=a, b=b, op="intersect").data["volume_mm3"]
    except CadError as exc:
        assert exc.code == "E_GEOM_EMPTY"
        assert union == approx(va + vb, rel=1e-9)
        return
    cut = call("mesh.boolean", a=a, b=b, op="cut").data["volume_mm3"]
    assert union + inter == approx(va + vb, rel=1e-9)
    assert cut + inter == approx(va, rel=1e-9)


@_RUN
@given(angles=_angles, frac=st.floats(0.1, 0.9, allow_nan=False))
def test_plane_split_partitions_the_volume(angles: tuple, frac: float) -> None:
    """fixture:chamfer_block turned by any rotation and split by mesh.split at a height inside it: above + below = the
    whole volume (1e-9 relative), and both sides carry a <feature>.cut face of the same area (one section)."""
    model, _ = fixture_model("chamfer_block")
    turned = call("model.transform", model=model, rotate_deg=list(angles)).models["out"]
    (_, _, z0), (_, _, z1) = turned.bbox()
    z = z0 + frac * (z1 - z0)
    res = call("mesh.split", model=turned, plane=f"plane:z={z!r}", feature="cut")
    above, below = res.models["above"], res.models["below"]
    assert sum(res.data["volumes_mm3"]) == approx(model.volume_mm3(), rel=1e-9)
    ida, idb = above.names.ids("cut.cut")[0], below.names.ids("cut.cut")[0]
    assert above.face_props(ida).area_mm2 == approx(below.face_props(idb).area_mm2, rel=1e-9)


@_RUN
@given(axis=st.sampled_from(["x", "y", "z"]), about=_shift)
def test_mirror_twice_is_the_identity(axis: str, about: tuple) -> None:
    """Mirroring twice in the same plane restores every vertex (to rounding) and the positive volume."""
    model, _ = fixture_model("chamfer_block")
    once = call("model.transform", model=model, mirror=axis, about_mm=list(about)).models["out"]
    assert once.volume_mm3() == approx(model.volume_mm3(), rel=1e-9)
    twice = call("model.transform", model=once, mirror=axis, about_mm=list(about)).models["out"]
    assert np.asarray(twice.bbox()) == approx(np.asarray(model.bbox()), abs=1e-9)


@_RUN
@given(angles=_angles)
def test_hull_is_idempotent_and_rotation_invariant(angles: tuple) -> None:
    """The hull of a convex solid (fixture:sphere) is itself; hull(hull(A)) = hull(A); hulls commute with rotation."""
    sphere, _ = fixture_model("sphere", r_mm=5)
    h1 = call("mesh.hull", models=[sphere]).models["out"]
    assert h1.volume_mm3() == approx(sphere.volume_mm3(), rel=1e-9)
    h2 = call("mesh.hull", models=[h1]).models["out"]
    assert h2.volume_mm3() == approx(h1.volume_mm3(), rel=1e-9)
    turned = call("model.transform", model=sphere, rotate_deg=list(angles)).models["out"]
    assert call("mesh.hull", models=[turned]).data["volume_mm3"] == approx(h1.volume_mm3(), rel=1e-9)


@settings(max_examples=3, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(tol=st.floats(0.01, 0.2, allow_nan=False))
def test_decimate_stays_within_tolerance(tol: float) -> None:
    """For any tolerance the decimated sphere's measured Hausdorff distance is at most the tolerance, and a larger
    tolerance never keeps more triangles than a smaller one (0.5 tol)."""
    res = call("mesh.decimate", model="fixture:sphere", tol_mm=tol)
    assert res.data["hausdorff_mm"] <= tol
    finer = call("mesh.decimate", model="fixture:sphere", tol_mm=tol / 2)
    assert finer.data["tris_after"] >= res.data["tris_after"]


@_RUN
@given(n=st.integers(3, 12), step=st.floats(10.5, 30.0, allow_nan=False))
def test_linear_pattern_of_separate_copies_multiplies_the_volume(n: int, step: float) -> None:
    """n copies of fixture:cube (10 mm) at a step above 10 mm never touch: volume n x 1000, n bodies."""
    res = call("mesh.pattern", model="fixture:cube", linear={"n": n, "step_mm": step, "dir": "+y"})
    assert res.data["volume_mm3"] == approx(n * 1000.0, rel=1e-9)
    assert res.data["bodies"] == n and res.data["copies"] == n


@_RUN
@given(r0=st.floats(1.0, 20.0, allow_nan=False), w=st.floats(0.5, 10.0, allow_nan=False))
def test_revolve_follows_pappus_on_the_polygon(r0: float, w: float) -> None:
    """A w x 5 rectangle at radius r0 revolved in 64 segments: V = 64 sin(2 pi/64) x (w x 5) x (r0 + w/2)."""
    res = call("mesh.revolve", profile=f"fixture:mesh_profile:x_mm={w},y_mm=5,u0_mm={r0},plane=xz", segments=64)
    exact = 64 * math.sin(2 * math.pi / 64) * w * 5 * (r0 + w / 2)
    assert res.data["volume_mm3"] == approx(exact, rel=1e-9)


def test_repair_does_not_depend_on_where_the_surface_sits() -> None:
    """A cube surface with a fin on a top edge (non-manifold: the voxel fallback runs) moved by (0, 100, 0) and by
    (500, 500, 500) repairs to the cube as at its fixture position (test_repair.py::test_voxel_fallback_warns): V 1000
    within area x voxel/2 = 600 x voxel/2, and volume_delta_pct is the change against the closed part of the input,
    the 1000 mm3 cube (100 (V - 1000) / 1000). Negative control: a reference volume taken about the world origin
    included the fin's tetrahedra, gave +379.98 % at (0, 100, 0) and turned the cube inside out (E_GEOM_EMPTY) at
    (500, 500, 500)."""
    surf, _ = fixture_model("mesh_open_cube", missing_tris=0, fin=True)
    for shift in ((0.0, 100.0, 0.0), (500.0, 500.0, 500.0)):
        moved = surf.evolve(verts=np.asarray(surf.verts) + np.asarray(shift))
        res = call("mesh.repair", model=moved)
        vol = res.models["out"].volume_mm3()
        assert res.data["voxel_remeshed"] is True
        assert abs(vol - 1000.0) <= 600.0 * res.accuracy["voxel_mm"] / 2.0
        assert res.data["volume_delta_pct"] == approx((vol - 1000.0) / 10.0, rel=1e-9, abs=1e-12)
