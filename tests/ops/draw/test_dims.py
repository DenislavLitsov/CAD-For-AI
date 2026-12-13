"""Acceptance tests of draw.dims (ARCHITECTURE.md 8.3): overall extents per view, hole diameters, distances."""

from __future__ import annotations

from typing import Any

from cad_for_ai.testing import approx, call


def _by(rows: list[dict[str, Any]], ref: str) -> dict[str, float]:
    return {r["kind"]: r["value_mm"] for r in rows if r["ref"] == ref and r["kind"] in ("width", "height")}


def test_box_views() -> None:
    """Views of the 10 x 20 x 30 box dimensioned overall: 10 x 30 front, 10 x 20 top, 20 x 30 right; the DIM layer
    holds one dim entity per row (value_mm echoed)."""
    views = call("draw.views", model="fixture:box", views=["front", "top", "right"]).models["out"]
    res = call("draw.dims", target=views, style="overall")
    rows = res.data["dims"]
    assert _by(rows, "front") == approx({"width": 10.0, "height": 30.0})
    assert _by(rows, "top") == approx({"width": 10.0, "height": 20.0})
    assert _by(rows, "right") == approx({"width": 20.0, "height": 30.0})
    dims = res.models["out"].layers["DIM"]
    assert len(dims) == len(rows) and all(d["type"] == "dim" for d in dims)


def test_holes() -> None:
    """fixture:plate_holes seen from the top: its four d5 holes (32-gon polygons on a mesh: holes by circle fit)
    give four diameters of 5.000 and nearest-neighbour centre distances of 20 (3 pairs); overall 80 x 20."""
    views = call("draw.views", model="fixture:plate_holes", views=["top"]).models["out"]
    rows = call("draw.dims", target=views).data["dims"]
    diam = [r["value_mm"] for r in rows if r["kind"] == "diameter"]
    dist = [r["value_mm"] for r in rows if r["kind"] == "distance"]
    assert diam == approx([5.0] * 4, rel=1e-9)
    assert dist == approx([20.0] * 3, rel=1e-9)
    assert _by(rows, "top") == approx({"width": 80.0, "height": 20.0})


def test_scale() -> None:
    """Views drawn at scale 2 are dimensioned with true sizes: the box front view is drawn 20 x 60 and dimensioned
    10 x 30; a sketch target is dimensioned on its profile (layer CUT): the 40 x 20 rectangle."""
    views = call("draw.views", model="fixture:box", views=["front"], scale=2).models["out"]
    rows = call("draw.dims", target=views, style="overall").data["dims"]
    assert _by(rows, "front") == approx({"width": 10.0, "height": 30.0})
    sk = call("draw.dims", target="fixture:sketch_rect", style="overall").data["dims"]
    assert _by(sk, "CUT") == approx({"width": 40.0, "height": 20.0})


def test_outline_circle_is_no_hole() -> None:
    """The tube fixture's top view (od 20, id 16): the outer circle is the outline (it spans the view, whose overall
    sizes already give 20 x 20), so the only hole is the bore, d 16, and no distance row of 0 joins two concentric
    circles (it once listed diameter 20 and distance 0)."""
    views = call("draw.views", model="fixture:tube", views=["top"]).models["out"]
    rows = [(r["kind"], r["value_mm"]) for r in call("draw.dims", target=views).data["dims"]]
    assert rows == [("width", approx(20.0)), ("height", approx(20.0)), ("diameter", approx(16.0))]
