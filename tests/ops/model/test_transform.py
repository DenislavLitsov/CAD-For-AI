"""Acceptance tests of model.transform (section 8.5): composition order, every model kind, names kept."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pytest

from cad_for_ai import save
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.registry import active
from cad_for_ai.kernel.asm import AsmModel, Joint, PartRef
from cad_for_ai.kernel.flat import FlatModel
from cad_for_ai.kernel.pointcloud import PointCloudModel
from cad_for_ai.kernel.select import select
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.kernel.toolpath import COLUMNS, FDM_COLUMNS, ToolpathModel
from cad_for_ai.lib.draw.sheet import bounds
from cad_for_ai.lib.meshops.pattern import matrix
from cad_for_ai.testing import approx, call, envelope, fixture_model


def test_translate_rotate_scale_mirror_mesh() -> None:
    """fixture:cube (x, y -5..5, z 0..10): rotate 90 deg about z then move +5 in x gives x 0..10, y -5..5; scale 2
    about the origin gives V = 8 x 1000; mirror x keeps V = 1000 (triangles flipped outward) and the face named
    side[+x] then faces -x."""
    res = call("model.transform", model="fixture:cube", translate_mm=[5, 0, 0], rotate_deg=[0, 0, 90])
    assert res.data["bbox_min_mm"] == approx([0.0, -5.0, 0.0], abs=1e-12)
    assert res.data["bbox_max_mm"] == approx([10.0, 5.0, 10.0], abs=1e-12)
    assert call("model.transform", model="fixture:cube", scale=2).models["out"].volume_mm3() == approx(8000.0)
    mirrored = call("model.transform", model="fixture:cube", mirror="x").models["out"]
    assert mirrored.volume_mm3() == approx(1000.0)
    side = mirrored.face_props(mirrored.names.ids("cube.side[+x]")[0])
    assert side.normal == approx((-1.0, 0.0, 0.0), abs=1e-12)


def test_rotation_order_and_axis_angle() -> None:
    """rotate_deg = (90, 0, 90) is extrinsic: x first, then z. A box 10 x 20 x 30: Rx(90) maps the extents to
    (10, 30, 20), then Rz(90) to (30, 10, 20). An axis-angle turn of 180 deg about +z through about (5, 0, 0) moves the
    cube's centre (0, 0, 5) to (10, 0, 5); an axis with angle 0 is the identity (no error: a sweep may start at 0);
    an angle without an axis is E_PARAM_MISSING on axis."""
    res = call("model.transform", model="fixture:box", rotate_deg=[90, 0, 90])
    ext = np.asarray(res.data["bbox_max_mm"]) - np.asarray(res.data["bbox_min_mm"])
    assert ext == approx([30.0, 10.0, 20.0], abs=1e-9)
    res = call("model.transform", model="fixture:cube", axis="+z", angle_deg=180, about_mm=[5, 0, 0])
    lo, hi = np.asarray(res.data["bbox_min_mm"]), np.asarray(res.data["bbox_max_mm"])
    assert (lo + hi) / 2 == approx([10.0, 0.0, 5.0], abs=1e-9)
    same = call("model.transform", model="fixture:cube", axis="+z", angle_deg=0)  # 0 deg: one point of a sweep
    assert np.asarray([same.data["bbox_min_mm"], same.data["bbox_max_mm"]]) == approx(
        np.array([[-5.0, -5.0, 0.0], [5.0, 5.0, 10.0]]), abs=1e-12
    )
    with pytest.raises(CadError) as info:
        call("model.transform", model="fixture:cube", angle_deg=30)
    assert info.value.code == "E_PARAM_MISSING" and info.value.param == "axis"


def test_the_description_says_in_which_order_the_steps_come() -> None:
    """An agent reads the short description, which has room for 350 tokens. Notes that are too long push the explanations
    of the parameters out of it, and only those say that the mirror comes first and the move last."""
    text = active().describe("model.transform").text()
    for doc in ("negate x, y or z (first)", "extrinsic x, y, z turns", "(after rotate_deg)", "move (last)"):
        assert doc in text


def test_every_kind() -> None:
    """Point clouds move their points; surfaces their vertices; a sketch's plane follows the rigid part (origin
    (0, 0, 0) moved by +5 z); a flat line (0,0)-(10,0) turned 90 deg about z becomes (0,0)-(0,10) and an arc's angles
    shift by 90; an assembly's placements and joint frames move; a toolpath moves in its plane, and scaling it is
    E_PARAM_RANGE."""
    cloud = PointCloudModel(points=np.array([[0.0, 0, 0], [1, 2, 3]]))
    moved = call("model.transform", model=cloud, translate_mm=[1, 1, 1]).models["out"]
    assert moved.points.tolist() == [[1.0, 1.0, 1.0], [2.0, 3.0, 4.0]]
    surf = fixture_model("cube")[0].to_surface()
    out = call("model.transform", model=surf, mirror="z").models["out"]
    assert out.bbox() == ((-5.0, -5.0, -10.0), (5.0, 5.0, 0.0))
    sk = SketchModel(entities=[{"id": "e0", "type": "circle", "c": [1, 2], "r": 3}])
    out = call("model.transform", model=sk, translate_mm=[0, 0, 5], scale=2).models["out"]
    assert out.plane[0] == (0.0, 0.0, 5.0) and out.entities[0]["r"] == 6.0 and list(out.entities[0]["c"]) == [2.0, 4.0]
    flat = FlatModel(
        layers={
            "CUT": [
                {"id": "e0", "type": "line", "p0": [0, 0], "p1": [10, 0]},
                {"id": "e1", "type": "arc", "c": [0, 0], "r": 5, "a0_deg": 0, "a1_deg": 90},
            ]
        }
    )
    out = call("model.transform", model=flat, rotate_deg=[0, 0, 90]).models["out"]
    line, arc = out.layers["CUT"]
    assert list(line["p1"]) == approx([0.0, 10.0], abs=1e-12)
    assert (arc["a0_deg"], arc["a1_deg"]) == approx((90.0, 180.0))
    cube = fixture_model("cube")[0]
    asm = AsmModel(
        parts={"a": PartRef(cube.version_hash(), "cube@v1"), "b": PartRef(cube.version_hash(), "cube@v1")},
        placements={"a": np.eye(4), "b": np.eye(4)},
        joints=(Joint("j", "revolute", "a", "b", (5.0, 0.0, 0.0), (0.0, 0.0, 1.0)),),
    ).with_parts({"a": cube, "b": cube})
    out = call("model.transform", model=asm, translate_mm=[0, 0, 3]).models["out"]
    assert out.placements["b"][2, 3] == 3.0 and out.joints[0].origin_mm == (5.0, 0.0, 3.0)
    cols = {k: np.zeros(2) for k in COLUMNS + FDM_COLUMNS}
    cols["x1_mm"] = np.array([10.0, 10.0])
    tp = ToolpathModel(cols=cols, header={"process": "fdm"})
    out = call("model.transform", model=tp, rotate_deg=[0, 0, 90], translate_mm=[0, 0, 0.2]).models["out"]
    assert out.cols["y1_mm"].tolist() == approx([10.0, 10.0]) and out.cols["z0_mm"].tolist() == approx([0.2, 0.2])
    with pytest.raises(CadError) as info:
        call("model.transform", model=tp, scale=2)
    assert info.value.code == "E_PARAM_RANGE"


@pytest.mark.brep
def test_brep_keeps_names() -> None:
    """fixture:bracket (V 18544.2124, 11 faces) mirrored, turned and scaled 2: V x 8, the same 11 face names."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    model, exact = fixture_model("bracket")
    out = call("model.transform", model=model, rotate_deg=[0, 0, 90], mirror="x", scale=2).models["out"]
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(out.solid(), props)
    assert props.Mass() == approx(exact["volume_mm3"] * 8, rel=1e-9)
    assert out.names.names() == model.names.names()
    assert math.isclose(out.bbox()[1][2] - out.bbox()[0][2], 16.0, rel_tol=1e-9)


@pytest.mark.parametrize("fixture", ["fixture:box", pytest.param("fixture:box:kernel=brep", marks=pytest.mark.brep)])
def test_points_planes_and_axes_move_with_the_part(fixture: str) -> None:
    """Tags for a point, a plane at a coordinate, the plane of a face and the axis of an edge of the box (x -5..5, y
    -10..10, z 0..30). After a quarter turn about x (y to z, z to -y) and 4 mm in x they are at the same place of the
    part: (1, 2, 3) went to (5, -3, 2), the plane z = 7 is y = -7. A plane that lies along no axis afterwards cannot be
    written, so its tag is dropped with a warning; the plane of the face is still there."""
    picks = {
        "spot": "point(1,2,3)",
        "level": "plane:z=7",
        "lid": "plane(box.top)",
        "hinge": "axis(box.top^box.side[+x])",
    }
    model = fixture
    for name, pick in picks.items():
        model = call("model.tag", model=model, name=name, select=pick).models["out"]
    out = call("model.transform", model=model, rotate_deg=[90, 0, 0], translate_mm=[4, 0, 0]).models["out"]
    where = {name: select(out, name).geometry for name in picks}
    assert where["spot"]["at_mm"] == pytest.approx((5, -3, 2))
    for name, y in (("level", -7), ("lid", -30)):
        assert abs(where[name]["normal"][1]) == pytest.approx(1) and where[name]["origin_mm"][1] == pytest.approx(y)
    assert abs(where["hinge"]["dir"][2]) == pytest.approx(1)
    assert where["hinge"]["point_mm"][:2] == pytest.approx((9, -30))
    env = envelope("model.transform", model=model, rotate_deg=[30, 0, 0], detail="full")
    assert [w["msg"] for w in env["warn"]] == ["model.transform: tag level lost: lies along no axis any more"]
    tilted = call("model.transform", model=model, rotate_deg=[30, 0, 0]).models["out"]
    assert set(tilted.tags) == {"spot", "lid", "hinge"}
    assert select(tilted, "lid").geometry["normal"] == pytest.approx((0, -0.5, 0.75**0.5))


MOVES = {
    "scaled": {"scale": 2},
    "inches": {"scale": 25.4, "about_mm": (3, 0, 0)},
    "mirrored x": {"mirror": "x"},
    "mirrored y": {"mirror": "y"},
    "mirrored z": {"mirror": "z"},
    "turned": {"rotate_deg": (0, 0, 35), "translate_mm": (4, -2, 0)},
    "all at once": {
        "scale": 0.5,
        "mirror": "x",
        "rotate_deg": (20, -35, 50),
        "about_mm": (5, 6, 7),
        "translate_mm": (1, 2, 3),
    },
}


def _fitted(**params: Any) -> SketchModel:
    """A fitted outline of about 42 x 25 mm, like a comma: it looks different from every side."""
    t = np.linspace(0, 2 * math.pi, 60, endpoint=False)
    x = (20 + 6 * np.cos(t - 0.6) + 3 * np.sin(2 * t)) * np.cos(t) + 10
    y = (12 + 5 * np.sin(t + 0.4)) * np.sin(t) + 6
    return call("sketch.spline_fit", points_mm=np.column_stack([x, y]).tolist(), closed=True, **params).models["out"]


def _box_and_centre(model: Any, m4: np.ndarray | None = None) -> np.ndarray:
    """The lower corner, the upper corner and the centre of the surface of an exact part or patch whose points went
    through the 4x4 matrix."""
    from cad_for_ai.kernel.brep import _triangulate

    verts, tris, _ = _triangulate(model.shape, 0.002, 5.0)
    p = np.asarray(verts) if m4 is None else np.asarray(verts) @ m4[:3, :3].T + m4[:3, 3]
    a, b, c = (p[np.asarray(tris)[:, k]] for k in range(3))
    area = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    return np.vstack([p.min(axis=0), p.max(axis=0), (a + b + c).T @ area / 3 / area.sum()])


@pytest.mark.brep
@pytest.mark.parametrize("name", MOVES)
def test_a_part_from_a_moved_fitted_outline_is_the_moved_part(name: str) -> None:
    """A fitted outline holds its exact curve beside the points that are drawn. The part that part.extrude builds from
    the moved outline has the box and the centre of the part from the first outline, moved by the same matrix, and it
    fits the outline that sketch.info and mesh.extrude read."""
    sketch, move = _fitted(plane="xz"), MOVES[name]
    m4, scale = matrix(**move), move.get("scale", 1)
    moved = call("model.transform", model=sketch, **move).models["out"]
    want = _box_and_centre(call("part.extrude", profile=sketch, distance_mm=4).models["out"], m4)
    part = call("part.extrude", profile=moved, distance_mm=4 * scale).models["out"]
    assert _box_and_centre(part) == approx(want, abs=0.004 * scale)
    shown = call("mesh.extrude", profile=moved, height_mm=4 * scale).models["out"]
    assert np.array(shown.bbox()) == approx(want[:2], abs=0.02 * scale)


@pytest.mark.brep
@pytest.mark.parametrize("name", ["scaled", "mirrored x", "all at once"])
def test_a_surface_and_a_pipe_follow_a_moved_fitted_curve(name: str) -> None:
    """part.surface_fill in the moved outline gives the moved surface. A pipe along an open fitted curve that was moved
    together with its round profile is the moved pipe."""
    move = MOVES[name]
    m4, scale = matrix(**move), move.get("scale", 1)
    rail = [[0, 0], [10, 2], [20, 9], [30, 10], [40, 4]]
    curve = call("sketch.spline_fit", points_mm=rail, tol_mm=0.01, plane="xz").models["out"]
    ring = call("sketch.circle", r_mm=2, plane="yz").models["out"]

    def shapes(outline: Any, curve: Any, ring: Any) -> list[Any]:
        filled = call("part.surface_fill", boundary=f"{save(outline, 'outline')}::all")
        pipe = call("part.sweep", profile=ring, path=f"{save(curve, 'curve')}::all")
        return [filled.models["out"], pipe.models["out"]]

    first = [_fitted(plane="plane:z=5"), curve, ring]
    moved = [call("model.transform", model=sketch, **move).models["out"] for sketch in first]
    for shape, want in zip(shapes(*moved), shapes(*first)):
        assert _box_and_centre(shape) == approx(_box_and_centre(want, m4), abs=0.004 * scale)


@pytest.mark.brep
def test_a_part_from_a_drawing_with_a_fitted_outline() -> None:
    """A drawing takes the fitted outline with its exact curve. After a turn and a mirror in its plane, and on a sheet
    of paper (scaled and moved there), the exact part lies where the drawn points are."""
    drawing = FlatModel(layers={"CUT": [dict(e) for e in _fitted().entities]})
    turned = call("model.transform", model=drawing, rotate_deg=[0, 0, 35], mirror="y", scale=2, translate_mm=[9, 4, 0])
    paper = call("draw.sheet", target=drawing, size="A3", scale=2)
    for flat in (turned.models["out"], paper.models["out"]):
        outline = FlatModel(layers={"CUT": flat.layers["CUT"]})
        part = call("part.extrude", profile=outline, distance_mm=1).models["out"]
        got = _box_and_centre(part)
        assert got[0, :2] == approx(np.array(outline.bbox()[0][:2]), abs=0.05)
        assert got[1, :2] == approx(np.array(outline.bbox()[1][:2]), abs=0.05)


def _drawing(op: str, target: Any = None) -> Any:
    """The top view of the bracket, or the drawing `target`, with the table that draw.auto_dims or draw.gdt adds."""
    if target is None:
        target = call("draw.views", model="fixture:bracket", views=["top"]).models["out"]
    frames = [{"kind": "parallelism", "value_mm": 0.05, "ref": "plate.end", "datums": ["plate.start"]}]
    params = {"frames": frames} if op == "draw.gdt" else {}
    return call(op, model="fixture:bracket", target=target, **params).models["out"]


@pytest.mark.brep
def test_a_table_that_is_drawn_later_goes_beside_the_moved_drawing() -> None:
    """draw.auto_dims notes where the next table goes, below its own. On a drawing that was moved and enlarged, draw.gdt
    writes its table with larger letters at the moved place, as if the finished drawing had been moved."""
    move = {"translate_mm": [300, 50, 0], "scale": 3}

    def texts(drawing: Any) -> list[tuple[Any, ...]]:
        return [(e["s"], *e["at"], e["h_mm"]) for e in drawing.layers["GDT"] if e["type"] == "text"]

    drawing = _drawing("draw.auto_dims")
    want = texts(call("model.transform", model=_drawing("draw.gdt", drawing), **move).models["out"])
    got = texts(_drawing("draw.gdt", call("model.transform", model=drawing, **move).models["out"]))
    assert len(want) > 3 and [t[0] for t in got] == [t[0] for t in want]
    assert np.array([t[1:] for t in got]) == approx(np.array([t[1:] for t in want]))


@pytest.mark.brep
@pytest.mark.parametrize("first", ["draw.auto_dims", "draw.gdt"])
def test_a_table_that_is_drawn_later_lies_over_nothing(first: str) -> None:
    """Letters stay upright when a drawing is turned or mirrored, so the place below the first table is not free there.
    The next table goes beside everything: the box round it does not touch the box round what was drawn before."""
    drawing = _drawing(first)
    turns = [{"rotate_deg": [0, 0, angle]} for angle in (90, 180, -90, 35)]
    for move in (*turns, {"mirror": "x"}, {"mirror": "y"}, {"mirror": "x", "scale": 3, "translate_mm": [300, 50, 0]}):
        moved = call("model.transform", model=drawing, **move).models["out"]
        old = len(moved.layers.get("GDT", ()))
        table = _drawing("draw.gdt", moved).layers["GDT"][old:]
        (x0, y0, x1, y1), (u0, v0, u1, v1) = bounds(moved.layers), bounds({"GDT": table})
        assert len(table) > 6 and (u0 > x1 or u1 < x0 or v0 > y1 or v1 < y0), move


def test_a_moved_drawing_says_what_its_dimensions_and_texts_mean() -> None:
    """Scaling makes the part of a drawing larger, not only its picture: a dimension of 10 mm says 20 mm. A text cannot
    follow, and it is not turned either: "X 15" in a hole table is wrong after a mirror. The reply says so. A drawing
    that is only moved, or that has no texts, has nothing to say."""
    dim = {"id": "e0", "type": "dim", "p0": [0, 0], "p1": [10, 0], "value_mm": 10}
    text = {"id": "e1", "type": "text", "at": [0, 5], "h_mm": 3, "s": "X 15"}
    drawing = FlatModel(layers={"DIM": [dim, text]})

    def summary(**move: Any) -> str:
        return envelope("model.transform", model=drawing, **move)["summary"]

    assert summary(scale=2).endswith("; dimensions state new lengths, texts keep their words")
    out = call("model.transform", model=drawing, scale=2).models["out"].layers["DIM"]
    assert (out[0]["value_mm"], out[1]["s"]) == (20.0, "X 15")
    for move in ({"rotate_deg": [0, 0, 90]}, {"axis": "+z", "angle_deg": -30}, {"mirror": "x"}):
        assert summary(**move).endswith("; texts stay upright and keep their words")
        assert "texts" not in envelope("model.transform", model="fixture:flat_square", **move)["summary"]
    for plain in (
        summary(translate_mm=[5, 0, 0]),
        envelope("model.transform", model="fixture:flat_square", scale=2)["summary"],
    ):
        assert "texts" not in plain and "lengths" not in plain


@pytest.mark.brep
def test_the_thickness_of_an_unfolded_sheet_grows_with_the_pattern() -> None:
    """A 2 mm sheet made twice as large is 4 mm thick, whether the exact sheet is scaled or its flat pattern. The box
    does not show that, so the reply says it: check.laser compares the new thickness with the limit of the laser, unless
    it is told that of another plate."""
    profile = "fixture:part_rect:w_mm=40,h_mm=30"
    sheet = call("sheet.base", profile=profile, thickness_mm=2, bend_radius_mm=2).models["out"]
    pattern = call("sheet.unfold", model=sheet).models["out"]
    env = envelope("model.transform", model=pattern, scale=2, save_as="twice")
    assert env["summary"].endswith("; the sheet is 4 mm thick now")
    unfolded = call("sheet.unfold", model=call("model.transform", model=sheet, scale=2).models["out"]).models["out"]
    for target in ("twice", unfolded):
        assert call("check.laser", target=target).data["stock_thickness_mm"] == 4
    assert call("check.laser", target="twice", thickness_mm=2).data["stock_thickness_mm"] == 2
    assert "thick" not in envelope("model.transform", model=pattern, rotate_deg=[0, 0, 90])["summary"]
    dims = call("draw.dims", target=pattern).models["out"]
    both = "; the sheet is 3.18375 mm thick now; dimensions state new lengths, texts keep their words"
    assert envelope("model.transform", model=dims, scale=1.591875)["summary"].endswith(both)
