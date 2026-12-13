"""model.faces acceptance (ARCHITECTURE.md 8.9): faces with ref, type, area, centroid, direction and radius."""

from __future__ import annotations

import math

import pytest

import cad_for_ai
from cad_for_ai.ops.model import faces as _faces  # noqa: F401 - registers model.faces
from cad_for_ai.testing import approx, call


def _rows(res):
    cols = res.data["faces"]["cols"]
    return {r[0]: dict(zip(cols, r)) for r in res.data["faces"]["rows"]}


def test_cube_and_bracket_faces() -> None:
    """Cube: 6 planes of 100 mm2 with outward normals (top +z at (0, 0, 10)). Plate with 4 holes d5: the hole walls
    are cylinders of radius 2.5 along z (n-gon walls fitted through their vertices)."""
    res = call("model.faces", model="fixture:cube")
    rows = _rows(res)
    assert res.data["n"] == 6 and all(r["type"] == "plane" and r["area_mm2"] == approx(100.0) for r in rows.values())
    assert rows["cube.top"]["dir"] == approx([0, 0, 1]) and rows["cube.top"]["centroid_mm"] == approx([0, 0, 10])
    holes = _rows(call("model.faces", model="fixture:plate_holes", select="faces(type=cyl)"))
    assert len(holes) == 4 and all(r["r_mm"] == approx(2.5) and r["dir"] == approx([0, 0, 1]) for r in holes.values())


@pytest.mark.brep
def test_bracket_faces_brep() -> None:
    """Bracket: 11 faces; plate.end is 2400 - 4 (4 - pi) - 25 pi with normal +z; the hole wall a cylinder r 5 of
    area 2 pi 5 x 8 and the blends r 2."""
    rows = _rows(call("model.faces", model="fixture:bracket"))
    assert len(rows) == 11
    assert rows["plate.end"]["area_mm2"] == approx(2400 - 4 * (4 - math.pi) - 25 * math.pi)
    assert rows["hole.wall[0]"]["r_mm"] == approx(5.0) and rows["hole.wall[0]"]["area_mm2"] == approx(80 * math.pi)
    assert sum(1 for r in rows.values() if r["type"] == "cyl" and r["r_mm"] == approx(2.0)) == 4


def test_select_limit_sketch_and_assembly() -> None:
    """limit cuts the table, n counts every match; sketches list their entities; an assembly lists every part's
    faces with part-qualified refs."""
    res = call("model.faces", model="fixture:cube", limit=2)
    assert res.data["n"] == 6 and len(res.data["faces"]["rows"]) == 2
    from cad_for_ai.kernel.asm import AsmModel, PartRef
    from cad_for_ai.kernel.fixtures import get_fixture
    from cad_for_ai.kernel.sketch import SketchModel

    cad_for_ai.save(SketchModel(entities=[{"id": "e0", "type": "circle", "c": [1, 2], "r": 3}]), "dot")
    rows = call("model.faces", model="dot").data["faces"]["rows"]
    assert rows == [["e0", "circle", approx(9 * math.pi), [1.0, 2.0, 0.0], None, 3.0]]
    cube, _ = get_fixture("cube")
    asm = AsmModel(parts={"lid": PartRef(cube.version_hash(), "lid@v1")}).with_parts({"lid": cube})
    refs = [r[0] for r in call("model.faces", model=asm).data["faces"]["rows"]]
    assert len(refs) == 6 and all(r.startswith("lid/cube.") for r in refs)


def test_point_cloud_has_no_faces() -> None:
    """A point cloud has no faces: E_KERNEL_MISMATCH naming param model with a fix (the core's raw "use one of:
    vertex" came through before)."""
    import numpy as np

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel.pointcloud import PointCloudModel

    with pytest.raises(CadError) as info:
        call("model.faces", model=PointCloudModel(points=np.array([[0.0, 0, 0], [1, 0, 0], [0, 1, 0]])))
    assert info.value.code == "E_KERNEL_MISMATCH" and info.value.param == "model" and info.value.fix


def test_summary_grammar() -> None:
    """One face reads "1 face" (the mesh torus is one label group typed other); six read "6 faces"."""
    from cad_for_ai.testing import envelope

    assert envelope("model.faces", model="fixture:torus")["summary"] == "1 face: 1 other"
    assert envelope("model.faces", model="fixture:cube")["summary"].startswith("6 faces: ")
