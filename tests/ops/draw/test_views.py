"""Acceptance tests of draw.views (ARCHITECTURE.md 8.3): extents of first-angle views and hidden lines, on meshes
(feature edges, ray visibility) and B-reps (build123d hidden-line removal)."""

from __future__ import annotations

import math
from typing import Any

import pytest

from cad_for_ai.testing import approx, call


def _rows(res: Any) -> dict[str, dict[str, Any]]:
    return {r["view"]: r for r in res.data["views"]}


def _plate_mesh() -> Any:
    """A 30 x 20 x 10 plate (centred) with a d4 through hole along z, the hole a 32-gon with vertices at x = +-2."""
    import manifold3d as m3d

    from cad_for_ai.kernel.mesh import MeshModel

    solid = m3d.Manifold.cube((30, 20, 10), True) - m3d.Manifold.cylinder(10, 2, 2, 32, True)
    return MeshModel.from_manifold(solid, feature="plate", roles_by_normal=True)


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
def test_box_extents(kernel: str) -> None:
    """The 10 x 20 x 30 box (x, y, z): front (looking along +y, x by z) 10 x 30, top (x by y) 10 x 20, right (looking
    along -x, y by z) 20 x 30; 4 visible edges per view and nothing hidden."""
    res = call("draw.views", model=f"fixture:box:kernel={kernel}", views=["front", "top", "right"])
    rows = _rows(res)
    assert (rows["front"]["width_mm"], rows["front"]["height_mm"]) == approx((10.0, 30.0))
    assert (rows["top"]["width_mm"], rows["top"]["height_mm"]) == approx((10.0, 20.0))
    assert (rows["right"]["width_mm"], rows["right"]["height_mm"]) == approx((20.0, 30.0))
    for row in rows.values():
        assert row["visible_edges"] == 4 and row["hidden_edges"] == 0


@pytest.mark.brep
def test_hidden_hole_brep() -> None:
    """A d4 hole through a 10 mm thick plate: in the front view its two silhouette lines are hidden behind the
    plate, 2 x 10 = 20.000 mm in total however HLR splits them; the top view shows the hole as a visible circle."""
    from build123d import Align, Box, Cylinder

    from cad_for_ai.kernel.brep import BrepModel

    al = (Align.CENTER, Align.CENTER, Align.MIN)
    plate = BrepModel.from_shape(Box(30, 20, 10, align=al) - Cylinder(2, 10, align=al), feature="plate")
    res = call("draw.views", model=plate, views=["front", "top"])
    rows = _rows(res)
    assert rows["front"]["hidden_length_mm"] == approx(20.0, abs=1e-9)
    hidden = res.models["out"].layers["HIDDEN_front"]
    assert sum(abs(e["p1"][1] - e["p0"][1]) for e in hidden) == approx(20.0, abs=1e-9)
    circles = [e for e in res.models["out"].layers["VISIBLE_top"] if e["type"] == "circle"]
    assert len(circles) == 1 and circles[0]["r"] == approx(2.0)


def test_hidden_hole_mesh() -> None:
    """The same plate as a mesh (32-gon hole): the hole's silhouette edges at x = +-2 are hidden (rays toward the
    viewer pass through the plate), 20.000 mm in total; its top and bottom polygons project onto the plate's own
    outline and are dropped (a visible line wins); hidden=false draws no hidden layer (negative control)."""
    res = call("draw.views", model=_plate_mesh(), views=["front"])
    row = _rows(res)["front"]
    assert row["hidden_length_mm"] == approx(20.0, abs=1e-9) and row["hidden_edges"] == 2
    xs = sorted(round(e["p0"][0], 9) for e in res.models["out"].layers["HIDDEN_front"])
    assert xs == [-2.0, 2.0]
    plain = call("draw.views", model=_plate_mesh(), views=["front"], hidden=False)
    assert "HIDDEN_front" not in plain.models["out"].layers and _rows(plain)["front"]["hidden_edges"] == 0


def test_first_angle_layout() -> None:
    """First-angle layout with gap 10: the front view stays in place (x -5..5, z 0..30 for the box), the top view
    goes below it (its top edge at 0 - 10 = -10, same x), the right view to its left (its right edge at -5 - 10 =
    -15, same heights); scale 2 doubles the drawing (front 20 x 60)."""
    res = call("draw.views", model="fixture:box", views=["front", "top", "right"], gap_mm=10)
    flat = res.models["out"]

    def box(layer: str) -> tuple[float, float, float, float]:
        pts = [p for e in flat.layers[layer] for p in (e["p0"], e["p1"])]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return (min(xs), min(ys), max(xs), max(ys))

    assert box("VISIBLE_front") == approx((-5.0, 0.0, 5.0, 30.0))
    top = box("VISIBLE_top")
    assert top[3] == approx(-10.0) and (top[0], top[2]) == approx((-5.0, 5.0))
    right = box("VISIBLE_right")
    assert right[2] == approx(-15.0) and (right[1], right[3]) == approx((0.0, 30.0))
    assert flat.meta["projection"] == "first_angle"
    big = call("draw.views", model="fixture:box", views=["front"], scale=2)
    assert (_rows(big)["front"]["width_mm"], _rows(big)["front"]["height_mm"]) == approx((20.0, 60.0))


def test_mesh_hidden_lines_under_curved_outlines() -> None:
    """The tube fixture (od 20, id 16, h 20) as a mesh, front view: the only hidden lines are the bore's two
    silhouettes x = +-8 (a polygon vertex at angle 0), 2 x 20 = 40.000 mm as on the B-rep; the bore's end polygons
    project onto the outline lines z = 0 and z = 20, which are many short visible pieces of the outer polygons,
    and are dropped all the same (they once survived: 53.3 mm in 38 pieces)."""
    res = call("draw.views", model="fixture:tube", views=["front"])
    row = _rows(res)["front"]
    assert row["hidden_length_mm"] == approx(40.0, abs=1e-9) and row["hidden_edges"] == 2
    xs = sorted(round(e["p0"][0], 9) for e in res.models["out"].layers["HIDDEN_front"])
    assert xs == [-8.0, 8.0]


def test_mesh_silhouette_next_to_an_edge_on_facet() -> None:
    """The cylinder fixture (r 5, h 20, 52 segments) as a mesh, iso view: the facet next to the right silhouette is
    seen edge-on, and the visibility ray of the silhouette must not hit it, so the silhouette stays visible (it
    once went to HIDDEN_iso). The hidden lines are the back half of the bottom polygon: within one 0.5 mm piece of
    the B-rep's half ellipse, semi-axes 5 and 5 / sqrt 3, half perimeter 12.612 (Ramanujan)."""
    res = call("draw.views", model="fixture:cylinder", views=["iso"])
    layers = res.models["out"].layers
    right = max(max(e["p0"][0], e["p1"][0]) for e in layers["VISIBLE_iso"])
    verticals = [e for e in layers["VISIBLE_iso"] if abs(e["p0"][0] - e["p1"][0]) < 1e-9]
    assert any(e["p0"][0] == approx(right) for e in verticals)
    assert not any(abs(e["p0"][0] - e["p1"][0]) < 1e-9 for e in layers["HIDDEN_iso"])
    a, b = 5.0, 5.0 / 3**0.5
    half = math.pi * (3 * (a + b) - math.sqrt((3 * a + b) * (a + 3 * b))) / 2
    assert _rows(res)["iso"]["hidden_length_mm"] == approx(half, abs=0.5)
