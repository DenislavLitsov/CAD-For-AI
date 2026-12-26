"""measure.summary acceptance (ARCHITECTURE.md 8.9): the first call on any model kind."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.ops.measure import summary as _summary  # noqa: F401 - registers measure.summary
from cad_for_ai.testing import approx, call, envelope, fixture_model


def test_cube_mesh_summary() -> None:
    """10 mm cube mesh: V 1000, A 600, size 10^3, box (-5,-5,0)..(5,5,10), 1 body, genus 0, watertight and valid,
    6 named faces, 12 triangles, 8 vertices; the envelope leads with the kind and size."""
    res = call("measure.summary", model="fixture:cube")
    d = res.data
    assert d["kind"] == "mesh" and d["units"] == "mm" and d["bodies"] == 1 and d["genus"] == 0
    assert d["volume_mm3"] == approx(1000.0) and d["area_mm2"] == approx(600.0)
    assert d["bbox_min_mm"] == approx([-5, -5, 0]) and d["size_mm"] == approx([10, 10, 10])
    assert d["watertight"] and d["valid"] and (d["faces"], d["tris"], d["points"]) == (6, 12, 8)
    env = envelope("measure.summary", model="fixture:cube")
    assert env["summary"] == "mesh, 10 x 10 x 10 mm, 1 body, V 1000 mm3, A 600 mm2" and env["method"] == "exact_mesh"


@pytest.mark.brep
def test_bracket_brep_summary() -> None:
    """Bracket: V = 19072 - 168 pi, A = 6240 + 70 pi (exact), 60 x 40 x 8, 1 body, genus 1 (the through hole),
    valid, watertight, 11 faces; no triangle counts for a B-rep."""
    d = call("measure.summary", model="fixture:bracket").data
    assert d["kind"] == "brep" and d["volume_mm3"] == approx(19072 - 168 * math.pi)
    assert d["area_mm2"] == approx(6240 + 70 * math.pi) and d["size_mm"] == approx([60, 40, 8], abs=1e-9)
    assert (d["bodies"], d["genus"], d["faces"]) == (1, 1, 11) and d["valid"] and d["watertight"]
    assert "tris" not in d


def test_every_kind() -> None:
    """Open surface (no volume, not watertight), point cloud (points and box only), sketch (exact profile area),
    flat (CUT regions), assembly (parts, summed volume, placed box), units assumed (W_UNITS_ASSUMED)."""
    from cad_for_ai.kernel.asm import AsmModel, PartRef
    from cad_for_ai.kernel.fixtures import get_fixture
    from cad_for_ai.kernel.flat import FlatModel
    from cad_for_ai.kernel.pointcloud import PointCloudModel
    from cad_for_ai.kernel.sketch import SketchModel
    from cad_for_ai.kernel.surface import SurfaceModel

    v = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1]], float)
    surf = call("measure.summary", model=SurfaceModel(verts=v, tris=np.array([[0, 1, 2], [0, 2, 3], [0, 1, 5]])))
    assert surf.data["kind"] == "surface" and surf.data["watertight"] is False and "volume_mm3" not in surf.data
    assert surf.data["area_mm2"] == approx(1.5) and surf.data["tris"] == 3
    cloud = call("measure.summary", model=PointCloudModel(points=np.array([[0, 0, 0], [3, 4, 5.0]])))
    assert cloud.data["points"] == 2 and cloud.data["size_mm"] == approx([3, 4, 5]) and cloud.method == "sampled"
    sk = SketchModel(entities=[{"id": "e0", "type": "circle", "c": [0, 0], "r": 2}])
    sketch = call("measure.summary", model=sk)
    assert sketch.data["area_mm2"] == approx(4 * math.pi) and sketch.data["bodies"] == 1
    assert sketch.data["size_mm"] == approx([4, 4, 0])
    flat = FlatModel(
        layers={"CUT": [{"id": "e0", "type": "polyline", "pts": [[0, 0], [5, 0], [5, 2]], "closed": True}]}
    )
    assert call("measure.summary", model=flat).data["area_mm2"] == approx(5.0)
    cube, _ = get_fixture("cube")
    shift = np.eye(4)
    shift[:3, 3] = [20.0, 0.0, 0.0]
    asm = AsmModel(
        parts={"a": PartRef(cube.version_hash(), "a@v1"), "b": PartRef(cube.version_hash(), "b@v1")},
        placements={"b": shift},
    ).with_parts({"a": cube, "b": cube})
    d = call("measure.summary", model=asm).data
    assert d["bodies"] == 2 and d["volume_mm3"] == approx(2000.0) and d["size_mm"] == approx([30, 10, 10])
    assumed = cube.evolve(meta={"units_source": "assumed"})
    env = envelope("measure.summary", model=assumed)
    assert env["data"]["units"] == "mm (assumed)" and env["summary"].endswith("(units assumed)")
    assert [w["code"] for w in env["warn"]] == ["W_UNITS_ASSUMED"]


@pytest.mark.brep
def test_inside_out_brep_is_invalid() -> None:
    """A 10 mm box whose faces were reversed is closed (watertight) but inside out: its volume integrates to -1000.
    measure.summary reports valid false and leaves the volume out (it used to report -1000 and valid true)."""
    from build123d import Box

    from cad_for_ai.kernel.brep import BrepModel

    res = call("measure.summary", model=BrepModel.from_shape(Box(10, 10, 10).wrapped.Reversed(), feature="box"))
    assert res.data["valid"] is False and "volume_mm3" not in res.data and res.data["watertight"] is True
    good = call("measure.summary", model=BrepModel.from_shape(Box(10, 10, 10), feature="box"))
    assert good.data["valid"] is True and good.data["volume_mm3"] == approx(1000.0)


def test_surfaces_of_several_bodies() -> None:
    """The first look at triangles that are no valid solid. Two 10 mm cubes that overlap by half: 1500 mm3 of material in one
    body, not valid. With a common face: 2000, two bodies, valid. One cube beside a second that is inside out: 2000, two
    bodies, not valid. One triangle turned: closed still, but without a volume."""
    from cad_for_ai.kernel.surface import SurfaceModel

    cube = fixture_model("cube", size_mm=10)[0].to_surface()
    v, t = np.asarray(cube.verts), np.asarray(cube.tris).astype(int)

    def look(shift: float, second: np.ndarray, first: np.ndarray = t) -> dict:
        verts, tris = np.vstack([v, v + [shift, 0, 0]]), np.vstack([first, second + len(v)])
        return call("measure.summary", model=SurfaceModel(verts=verts, tris=tris)).data

    cases = {
        "overlap": (look(5, t), 1500, 1, False),
        "touch": (look(10, t), 2000, 2, True),
        "inside out": (look(20, t[:, ::-1]), 2000, 2, False),
    }
    for name, (data, volume, bodies, valid) in cases.items():
        assert (data["volume_mm3"], data["bodies"], data["valid"]) == (pytest.approx(volume), bodies, valid), name
        assert data["watertight"] is True, name
    one = np.vstack([t[:1, ::-1], t[1:]])
    data = look(20, t, one)
    assert data["watertight"] is True and data["valid"] is False and data.get("volume_mm3") is None
