"""measure.ray acceptance (ARCHITECTURE.md 8.9): every crossing with distance, point, face and outward normal."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.ops.measure import ray as _ray  # noqa: F401 - registers measure.ray
from cad_for_ai.testing import approx, call, envelope


def test_cube_through() -> None:
    """From (0, 0, 20) down: the top at 10 (normal +z, entering) and the bottom at 20 (normal -z, leaving); a ray
    shorter than 10 hits nothing."""
    res = call("measure.ray", model="fixture:cube", origin_mm=[0, 0, 20], dir="-z")
    rows = res.data["hits"]["rows"]
    assert [r[0] for r in rows] == [approx(10.0), approx(20.0)]
    assert [r[2] for r in rows] == ["cube.top", "cube.bottom"]
    assert rows[0][3] == approx([0, 0, 1]) and rows[1][3] == approx([0, 0, -1])
    assert rows[0][1] == approx([0, 0, 10], abs=1e-12)
    none = envelope("measure.ray", model="fixture:cube", origin_mm=[0, 0, 20], dir="-z", max_mm=5)
    assert none["summary"] == "no hit within 5 mm"


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
def test_sphere_and_hole_both_kernels(kernel: str) -> None:
    """Along +x through the sphere's centre height from x = -20: in at 10 (x = -10), out at 30 (x = +10) - the
    equator's vertices lie at angle 0 and pi on the mesh too, so both kernels are exact here."""
    res = call("measure.ray", model=f"fixture:sphere:kernel={kernel}", origin_mm=[-20, 0, 10], dir=[1, 0, 0])
    rows = res.data["hits"]["rows"]
    assert [r[0] for r in rows] == [approx(10.0, abs=1e-7), approx(30.0, abs=1e-7)]
    assert rows[0][3][0] < 0 < rows[1][3][0]


@pytest.mark.brep
def test_bracket_through_hole() -> None:
    """Bracket at mid height along +x from x = -40: side w at -30, the hole wall at 10 and 20, side e at 30."""
    rows = call("measure.ray", model="fixture:bracket", origin_mm=[-40, 0, 4], dir="+x").data["hits"]["rows"]
    assert [r[0] for r in rows] == [approx(10.0), approx(50.0), approx(60.0), approx(70.0)]
    assert [r[2] for r in rows] == ["plate.side[w]", "hole.wall[0]", "hole.wall[0]", "plate.side[e]"]


def test_open_surface_is_rejected() -> None:
    """Negative control: an open-top cube surface cannot tell entering from leaving hits, so the ray is
    E_KERNEL_MISMATCH with a fix; the closed cube (the repaired model) gives its two hits."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel.surface import SurfaceModel

    v = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], float)
    quads = [(0, 3, 2, 1), (1, 2, 6, 5), (0, 4, 7, 3), (3, 7, 6, 2), (0, 1, 5, 4)]
    tris = [t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))]
    with pytest.raises(CadError) as info:
        call("measure.ray", model=SurfaceModel(verts=v, tris=np.array(tris)), origin_mm=[0.5, 0.5, 2], dir="-z")
    assert info.value.code == "E_KERNEL_MISMATCH" and "mesh.repair" in info.value.fix
    assert len(call("measure.ray", model="fixture:cube", origin_mm=[0, 0, 20], dir="-z").data["hits"]["rows"]) == 2
