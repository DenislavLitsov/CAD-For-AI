"""measure.point acceptance (ARCHITECTURE.md 8.9): inside or outside, distance to the surface, nearest point."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.ops.measure import point as _point  # noqa: F401 - registers measure.point
from cad_for_ai.testing import approx, call


def test_cube_inside_and_outside() -> None:
    """10 mm cube (z 0..10): (0, 0, 20) is outside, 10 above the top; (1, 2, 3) is inside, 3 from the bottom at
    (1, 2, 0); a point on the top face is inside at distance 0."""
    out = call("measure.point", model="fixture:cube", at_mm=[0, 0, 20])
    assert out.data["inside"] is False and out.data["distance_mm"] == approx(10.0)
    assert out.data["nearest_mm"] == approx([0, 0, 10], abs=1e-12) and out.data["ref"] == "cube.top"
    inside = call("measure.point", model="fixture:cube", at_mm=[1, 2, 3])
    assert inside.data["inside"] is True and inside.data["distance_mm"] == approx(3.0)
    assert inside.data["nearest_mm"] == approx([1, 2, 0], abs=1e-12) and inside.data["ref"] == "cube.bottom"
    on = call("measure.point", model="fixture:cube", at_mm=[2, 2, 10])
    assert on.data["inside"] is True and on.data["distance_mm"] == approx(0.0, abs=1e-12)


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
def test_sphere_both_kernels(kernel: str) -> None:
    """Sphere r 10 centred (0, 0, 10): (0, 0, 30) is 10 from the pole (0, 0, 20), a mesh vertex on the sphere, on
    both kernels; the centre is inside."""
    res = call("measure.point", model=f"fixture:sphere:kernel={kernel}", at_mm=[0, 0, 30])
    assert res.data["distance_mm"] == approx(10.0, abs=1e-7) and res.data["inside"] is False
    assert res.data["nearest_mm"] == approx([0, 0, 20], abs=1e-7) and res.data["ref"] == "sphere.surface"
    assert call("measure.point", model=f"fixture:sphere:kernel={kernel}", at_mm=[0, 0, 10]).data["inside"] is True


@pytest.mark.brep
def test_bracket_hole_point() -> None:
    """A point on the bracket's hole axis at mid height is outside, 5 from the hole wall."""
    res = call("measure.point", model="fixture:bracket", at_mm=[15, 0, 4])
    assert res.data["inside"] is False and res.data["distance_mm"] == approx(5.0, abs=1e-7)
    assert res.data["ref"] == "hole.wall[0]"


def test_open_surface_is_rejected() -> None:
    """Negative control: an open-top cube surface has no inside, so the query is E_KERNEL_MISMATCH with a fix,
    never a raw exception; the closed cube (the repaired model) answers."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel.surface import SurfaceModel

    v = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], float)
    quads = [(0, 3, 2, 1), (1, 2, 6, 5), (0, 4, 7, 3), (3, 7, 6, 2), (0, 1, 5, 4)]
    tris = [t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))]
    with pytest.raises(CadError) as info:
        call("measure.point", model=SurfaceModel(verts=v, tris=np.array(tris)), at_mm=[0.5, 0.5, 0.5])
    assert info.value.code == "E_KERNEL_MISMATCH" and "mesh.repair" in info.value.fix
    assert call("measure.point", model="fixture:cube", at_mm=[0, 0, 5]).data["inside"] is True


@pytest.mark.brep
def test_open_and_inside_out_breps_have_no_inside() -> None:
    """An open B-rep shell (a 10 mm box without its top) has no inside: the point query answered inside false at
    its centre; a box with reversed faces swapped inside and outside. Both are E_MODEL_INVALID (param model), like a
    mesh surface is E_KERNEL_MISMATCH; the closed, outward box has (0, 0, 0) inside, 5 from its walls."""
    from build123d import Box, Shell

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel.brep import BrepModel

    box = Box(10, 10, 10)
    shell = BrepModel.from_shape(Shell([f for f in box.faces() if f.normal_at().Z < 0.5]), feature="tray")
    flipped = BrepModel.from_shape(box.wrapped.Reversed(), feature="box")
    for model in (shell, flipped):
        for op, extra in (("measure.point", {"at_mm": [0, 0, 0]}), ("measure.ray", {"origin_mm": [0, 0, 20]})):
            with pytest.raises(CadError) as info:
                call(op, model=model, dir="-z", **extra) if op == "measure.ray" else call(op, model=model, **extra)
            assert info.value.code == "E_MODEL_INVALID" and info.value.param == "model"
    ok = call("measure.point", model=BrepModel.from_shape(box, feature="box"), at_mm=[0, 0, 0])
    assert ok.data["inside"] is True and ok.data["distance_mm"] == approx(5.0)


def test_kind_specific_fix() -> None:
    """A point cloud has no inside: E_KERNEL_MISMATCH whose message is grammatical and whose fix fits the kind (make
    a solid of the points, not mesh.repair)."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel.pointcloud import PointCloudModel

    cloud = PointCloudModel(points=np.array([[0.0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]]))
    with pytest.raises(CadError) as info:
        call("measure.point", model=cloud, at_mm=[0, 0, 0])
    err = info.value
    assert err.code == "E_KERNEL_MISMATCH" and err.param == "model"
    assert err.msg == "a pointcloud model is not a closed solid, so it has no inside"
    assert "mesh.hull" in (err.fix or "")
