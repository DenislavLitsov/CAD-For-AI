"""measure.silhouette acceptance: the 10 x 20 x 30 box from the top, the sphere r10 (its
72-gon equator on the mesh, 314.159 within the tessellation bound on the B-rep), the six views and their frames,
holes seen through and the sketch."""

from __future__ import annotations

import math

import manifold3d as m3d
import numpy as np
import pytest

import cad_for_ai
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.ops.measure import silhouette as _silhouette  # noqa: F401 - registers measure.silhouette
from cad_for_ai.testing import approx, call, envelope, polygon


def test_box_from_the_top() -> None:
    """The box 10 x 20 x 30 (x, y, z) seen from the top (along -z): width 10 (x), height 20 (y), area 200.000, one
    loop; the projection is exact on meshes."""
    res = call("measure.silhouette", model="fixture:box", view="top")
    assert res.data == {"width_mm": approx(10.0), "height_mm": approx(20.0), "area_mm2": approx(200.0), "loops": 1}
    assert res.method == "exact_mesh"
    assert (
        envelope("measure.silhouette", model="fixture:box")["summary"]
        == "top: 10.000 x 20.000 mm, area 200.000 mm2, 1 loop"
    )


def test_sphere_is_its_equator() -> None:
    """The mesh sphere r 10 (72 segments, a ring on the equator) seen from the top is its equator 72-gon:
    72/2 r^2 sin(2 pi / 72) = 313.761 mm2 (polygon-exact), 20 wide and high (vertices at angle 0 and 90 deg)."""
    res = call("measure.silhouette", model="fixture:sphere")
    assert res.data["area_mm2"] == approx(polygon(72).area_mm2(10.0), rel=1e-9)
    assert res.data["width_mm"] == approx(20.0) and res.data["height_mm"] == approx(20.0)


@pytest.mark.brep
def test_sphere_brep_within_tessellation() -> None:
    """The B-rep sphere r 10 is projected from its tessellation: pi r^2 = 314.159 mm2 within the declared bound
    abs_mm2 = chord x perimeter (an inscribed outline loses less than that)."""
    res = call("measure.silhouette", model="fixture:sphere:kernel=brep")
    assert res.method == "tess"
    assert res.data["area_mm2"] == approx(math.pi * 100.0, abs=res.accuracy["abs_mm2"])
    assert res.data["width_mm"] == approx(20.0, abs=2 * res.accuracy["abs_mm"])


def test_views_and_frames() -> None:
    """The box from each view (ISO first angle; front looks along +y, right along -x): front and back 10 x 30,
    right and left 20 x 30, top and bottom 10 x 20. The sketch plane's normal points at the viewer (front: -y,
    right: +x) and its x axis is the image right (front: +x, right: +y)."""
    sizes = {
        "top": (10, 20),
        "bottom": (10, 20),
        "front": (10, 30),
        "back": (10, 30),
        "right": (20, 30),
        "left": (20, 30),
    }
    for view, (w, h) in sizes.items():
        res = call("measure.silhouette", model="fixture:box", view=view)
        assert (res.data["width_mm"], res.data["height_mm"]) == (approx(w), approx(h)), view
        assert res.data["area_mm2"] == approx(w * h)
    front = call("measure.silhouette", model="fixture:box", view="front").models["out"]
    assert front.plane[1] == approx((1.0, 0.0, 0.0)) and front.plane[2] == approx((0.0, -1.0, 0.0))
    right = call("measure.silhouette", model="fixture:box", view="right").models["out"]
    assert right.plane[1] == approx((0.0, 1.0, 0.0)) and right.plane[2] == approx((1.0, 0.0, 0.0))


def test_holes_seen_through_and_the_sketch() -> None:
    """The plate with four d5 holes from the top: 80 x 20 with five loops (the outline and the four holes, each a
    36-gon r 2.5), area 1600 - 4 x 18 r^2 sin(2 pi / 36) (polygon-exact). With simplify_mm 0 the sketch keeps every
    vertex: five closed polylines whose shoelace areas match. From the front the holes are hidden: one loop
    80 x 5."""
    res = call("measure.silhouette", model="fixture:plate_holes", simplify_mm=0)
    assert res.data["loops"] == 5 and res.data["width_mm"] == approx(80.0) and res.data["height_mm"] == approx(20.0)
    assert res.data["area_mm2"] == approx(1600.0 - 4 * polygon(36).area_mm2(2.5), rel=1e-9)
    sketch = res.models["out"]
    assert [e["type"] for e in sketch.entities] == ["polyline"] * 5 and all(e["closed"] for e in sketch.entities)

    def shoelace(pts: list[list[float]]) -> float:
        p = np.asarray(pts)
        return 0.5 * float(np.dot(p[:, 0], np.roll(p[:, 1], -1)) - np.dot(p[:, 1], np.roll(p[:, 0], -1)))

    areas = [shoelace(e["pts"]) for e in sketch.entities]
    assert sum(areas) == approx(res.data["area_mm2"], rel=1e-9) and areas[0] > 0 > areas[1]
    front = call("measure.silhouette", model="fixture:plate_holes", view="front")
    assert front.data["loops"] == 1 and front.data["area_mm2"] == approx(80.0 * 5.0)


def test_input_name_keeps_the_solid() -> None:
    """The sketch is saved as <input>-silhouette, so the input's name keeps meaning the solid: a mesh saved as part1
    and seen from the front gives models.out part1-silhouette@v1, and part1 still loads as the mesh at v1; a fixture
    input names box-silhouette."""
    cad_for_ai.save(MeshModel.from_manifold(m3d.Manifold.cube((10, 20, 30)), feature="part1"), "part1")
    env = envelope("measure.silhouette", model="part1", view="front")
    assert env["models"]["out"] == "part1-silhouette@v1"
    assert cad_for_ai.load("part1").kind == "mesh" and cad_for_ai.load("part1-silhouette").kind == "sketch"
    assert envelope("measure.silhouette", model="fixture:box")["models"]["out"] == "box-silhouette@v1"
