"""Acceptance tests of mesh.bodies (section 8.5)."""

from __future__ import annotations

import manifold3d
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.testing import approx, call


def _with_sliver() -> MeshModel:
    """A 10 mm cube and, apart from it, a 0.1 mm cube of 0.001 mm3, one model (built without the boolean guards)."""
    big = manifold3d.Manifold.cube((10.0, 10.0, 10.0))
    tiny = manifold3d.Manifold.cube((0.1, 0.1, 0.1)).translate((20.0, 0.0, 0.0))
    both = manifold3d.Manifold.batch_boolean([big, tiny], manifold3d.OpType.Add)
    return MeshModel.from_manifold(both, feature="part", roles_by_normal=True)


def test_list_and_split() -> None:
    """fixture:two_boxes has 2 bodies of 1000 each in body order (x < 0 first); split gives models part0 and part1."""
    res = call("mesh.bodies", model="fixture:two_boxes")
    assert res.data["count"] == 2 and res.data["kept"] == 2
    rows = res.data["bodies"]
    assert [r["volume_mm3"] for r in rows] == approx([1000.0, 1000.0])
    assert rows[0]["bbox_max_mm"][0] < 0 < rows[1]["bbox_min_mm"][0]
    res = call("mesh.bodies", model="fixture:two_boxes", action="split")
    assert sorted(res.models) == ["part0", "part1"] and res.models["part1"].volume_mm3() == approx(1000.0)


def test_drop_small_removes_a_sliver() -> None:
    """drop_small with the default min_volume_mm3 0.01 removes the 0.001 mm3 sliver body: 1 of 2 bodies kept, 1000."""
    model = _with_sliver()
    assert model.bodies() == 2
    res = call("mesh.bodies", model=model, action="drop_small")
    assert res.data["count"] == 2 and res.data["kept"] == 1
    out = res.models["out"]
    assert out.bodies() == 1 and out.volume_mm3() == approx(1000.0)


def test_keep_largest() -> None:
    """keep_largest returns the 10 mm cube only."""
    res = call("mesh.bodies", model=_with_sliver(), action="keep_largest")
    assert res.data["kept"] == 1 and res.models["out"].volume_mm3() == approx(1000.0)


def _cubes(edges: list[float]) -> MeshModel:
    """Cubes of the given edges side by side along x (3 mm apart), one model built without the boolean guards."""
    cubes, x = [], 0.0
    for e in edges:
        cubes.append(manifold3d.Manifold.cube((e, e, e)).translate((x, 0.0, 0.0)))
        x += e + 3.0
    joined = manifold3d.Manifold.batch_boolean(cubes, manifold3d.OpType.Add)
    return MeshModel.from_manifold(joined, feature="part", roles_by_normal=True)


def test_drop_small_keeps_tiny_bodies_it_reports() -> None:
    """Cubes of 10, 0.09 and 1 mm (1000, 7.29e-4 and 1 mm3) with min_volume_mm3 1e-4: all three are kept, and the
    result holds all three, V = 1001.000729 (negative control: joining them with a guarded boolean dropped the
    7.29e-4 mm3 body as a sliver while kept said 3)."""
    res = call("mesh.bodies", model=_cubes([10.0, 0.09, 1.0]), action="drop_small", min_volume_mm3=1e-4)
    out = res.models["out"]
    assert res.data["kept"] == 3 and res.data["kept_ids"] == [0, 1, 2]
    assert out.bodies() == 3 and out.volume_mm3() == approx(1000.0 + 0.09**3 + 1.0, rel=1e-12)


def test_keep_largest_reports_the_kept_id_and_split_is_capped() -> None:
    """keep_largest of two equal boxes keeps the first in body order (kept_ids [0]). A split of 21 bodies is
    E_TOO_LARGE on action (at most 20 models): with 21 equal cubes there is no retry; with cubes of edge 1..21 the
    retry is drop_small at a volume between the 20th and 21st largest (1^3 and 2^3), which keeps the 20 largest."""
    res = call("mesh.bodies", model="fixture:two_boxes", action="keep_largest")
    assert res.data["kept"] == 1 and res.data["kept_ids"] == [0]
    with pytest.raises(CadError) as info:
        call("mesh.bodies", model=_cubes([1.0] * 21), action="split")
    assert info.value.code == "E_TOO_LARGE" and info.value.param == "action" and info.value.retry is None
    with pytest.raises(CadError) as info:
        call("mesh.bodies", model=_cubes([float(e) for e in range(1, 22)]), action="split")
    assert info.value.retry == {"action": "drop_small", "min_volume_mm3": approx(4.5)}
