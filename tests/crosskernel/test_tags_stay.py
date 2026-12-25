"""Tags and requirements stay on the faces they were put on, in both kernels (ARCHITECTURE.md 2.6). The part is a 70 x 30 x 8
plate (top at z 4) with two bores made by booleans with cylinders, all with default names, so that plate and tools share
the names primitive1.*. Its tags: `bore` on the d 5 bore at x 0, `top`, `right` (the face at x 35) and `rim` (the edge
between the two). Where the tagged faces are after an edit is read from their surfaces, areas and lengths, never from
their names; the expected numbers come from the formulas in the tables."""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import cad_for_ai as cad
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.execute import execute, in_process
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ModelRef, NonNegLength
from cad_for_ai.kernel.model import Intent
from cad_for_ai.kernel.select import entity_at, select
from cad_for_ai.lib.meshops.pattern import matrix
from cad_for_ai.testing import call

pytestmark = pytest.mark.brep

N = 32  # segments of the mesh cylinders
KERNELS = {"part": {}, "mesh": {"segments": N}}
BOOLEANS = ("part.boolean", "mesh.boolean", "mesh.boolean_exact")
TURNS: dict[str, dict[str, Any]] = {
    "move": {"translate_mm": [100, 50, 5]},
    "quarter turn": {"rotate_deg": [0, 0, 90]},
    "half turn": {"rotate_deg": [0, 0, 180]},
    "slanted turn": {"rotate_deg": [0, 0, 100]},
    "turned over": {"rotate_deg": [180, 0, 0]},
    "tilted": {"rotate_deg": [20, 90, 35]},
    "mirror x": {"mirror": "x"},
    "mirror z": {"mirror": "z"},
    "twice as large": {"scale": 2},
}


def _circle(ns: str, r: float) -> float:
    """The area of the circle, or of the regular polygon the mesh kernel has instead."""
    return math.pi * r * r if ns == "part" else N / 2 * r * r * math.sin(2 * math.pi / N)


def _outline(ns: str, r: float) -> float:
    return 2 * math.pi * r if ns == "part" else 2 * N * r * math.sin(math.pi / N)


def _out(op: str, /, role: str = "out", **params: Any) -> Any:
    return call(op, **params).models[role]


def _box(ns: str, size: list[float], at: tuple[float, float, float] = (0, 0, 0)) -> Any:
    model = _out(f"{ns}.primitive", shape="box", size_mm=size)
    return _out("model.transform", model=model, translate_mm=list(at))


def _pin(ns: str, r: float, h: float, at: tuple[float, float, float] = (0, 0, 0)) -> Any:
    model = _out(f"{ns}.primitive", shape="cylinder", r_mm=r, h_mm=h, **KERNELS[ns])
    return _out("model.transform", model=model, translate_mm=list(at))


def _square_at(x: float) -> Any:
    """A sketch of an 8 x 8 square around (x, 0)."""
    return _out("model.transform", model=_out("sketch.rect", w_mm=8, h_mm=8), translate_mm=[x, 0, 0])


def _face_at(model: Any, x: float, y: float) -> str:
    """The name of the cylinder about (x, y)."""
    faces = [
        f for f in _faces(model, "faces(type=cyl)") if math.hypot(f.axis_point_mm[0] - x, f.axis_point_mm[1] - y) < 0.1
    ]
    assert len(faces) == 1
    return faces[0].name


def _faces(model: Any, selector: str) -> list[Any]:
    sel = select(model, selector, one=False)
    assert sel.kind == "face"
    return [model.face_props(i) for i in sel.ids]


@pytest.fixture(scope="module")
def tagged() -> dict[str, Any]:
    out = {}
    for ns in KERNELS:
        model = _out(f"{ns}.boolean", a=_box(ns, [70, 30, 8]), b=_pin(ns, 2.5, 30), op="cut")
        model = _out(f"{ns}.boolean", a=model, b=_pin(ns, 3, 30, (20, 0, 0)), op="cut")
        bore = _face_at(model, 0, 0)
        for name, select_ in {
            "bore": bore,
            "top": "faces(normal=+z)",
            "right": "face(near = (35, 0, 0))",
            "rim": "edge(near=(35, 0, 4))",
        }.items():
            model = _out("model.tag", model=model, name=name, select=select_)
        size = {"nominal_mm": 5, "plus_mm": 0.05, "minus_mm": 0.05}
        model = _out("model.intent", model=model, kind="dimension", targets=["bore"], params=size)
        out[ns] = _out("model.intent", model=model, kind="fixture", targets=["face(near=(35, 0, 0))"])
    return out


def _turn(**params: Any) -> np.ndarray:
    from cad_for_ai.lib.meshops import pattern

    return pattern.matrix(**{**params, "rotate_deg": params.get("rotate_deg", (0, 0, 0))})


# edit -> what it does, and the area of `bore`, `top` and `right` and the length of `rim` it leaves (None: gone).
# Unchanged are 2.5 mm x 8 mm of bore, 70 x 30 minus the two circles, 30 x 8 and 30 mm.
Edit = tuple[Callable[[str, Any], Any], Callable[[str], dict[str, Any]]]
EDITS: dict[str, Edit] = {
    "a hole further left": (
        lambda ns, m: _out(f"{ns}.boolean", a=m, b=_pin(ns, 4.5, 30, (-20, 0, 0)), op="cut"),
        lambda ns: {"top": -_circle(ns, 4.5)},
    ),
    "a boss further left": (
        lambda ns, m: _out(f"{ns}.boolean", a=m, b=_pin(ns, 4, 14, (-20, 0, 3)), op="union"),
        lambda ns: {"top": -_circle(ns, 4)},
    ),
    "a pocket in the top": (
        lambda ns, m: _out(f"{ns}.boolean", a=m, b=_box(ns, [10, 10, 4], (-22, 0, 4)), op="cut"),
        lambda ns: {"top": -100.0},
    ),
    "the exact boolean": (
        lambda ns, m: (
            m if ns == "part" else _out("mesh.boolean_exact", a=m, b=_box(ns, [10, 10, 4], (-22, 0, 4)), op="cut")
        ),
        lambda ns: {} if ns == "part" else {"top": -100.0},
    ),
    "a slot through the top": (
        lambda ns, m: _out(f"{ns}.boolean", a=m, b=_box(ns, [90, 4, 6], (0, 10, 4)), op="cut"),
        lambda ns: {"top": -280.0, "right": -12.0, "rim": -4.0},
    ),
    "the left end cut off": (
        lambda ns, m: _out(f"{ns}.split", role="above", model=m, plane="plane:x=-10"),
        lambda ns: {"top": -750.0},
    ),
    "the upper half cut off": (
        lambda ns, m: _out(f"{ns}.split", role="below", model=m, plane="plane:z=0"),
        lambda ns: {"bore": -0.5, "top": None, "right": -120.0, "rim": None},
    ),
    "the bore filled": (
        lambda ns, m: _out(f"{ns}.boolean", a=m, b=_box(ns, [8, 8, 6]), op="union"),
        lambda ns: {"bore": -0.75},
    ),
    "a copy beside it": (
        lambda ns, m: (
            _out(f"{ns}.pattern", model=m, linear={"n": 2, "step_mm": 100, "dir": "+y"})
            if ns == "mesh"
            else _out("part.mirror", model=m, plane="plane:x=-40")
        ),
        lambda ns: {},
    ),
}
PART_EDITS: dict[str, Edit] = {
    "part.hole": (
        lambda ns, m: _out("part.hole", model=m, face="top", at_mm=[[-20, 0]], diameter_mm=9),
        lambda ns: {"top": -math.pi * 4.5**2},
    ),
    "part.fillet": (
        lambda ns, m: _out("part.fillet", model=m, edges="primitive1.side[+x]^primitive1.side[+y]", radius_mm=3),
        lambda ns: {"top": -(9 - 9 * math.pi / 4), "right": -24.0, "rim": -3.0},
    ),
    "part.chamfer of the tagged edge": (
        lambda ns, m: _out("part.chamfer", model=m, edges="rim", distance_mm=1),
        lambda ns: {"top": -30.0, "right": -30.0, "rim": None},
    ),
    "part.shell": (
        lambda ns, m: _out("part.shell", model=m, open_faces="primitive1.bottom", thickness_mm=2),
        lambda ns: {},
    ),
    "part.extrude of a boss": (
        lambda ns, m: _out("part.extrude", profile=_square_at(-22), model=m, distance_mm=10, op="union"),
        lambda ns: {"top": -64.0},
    ),
    "part.heal": (lambda ns, m: _out("part.heal", model=m), lambda ns: {}),
    "part.mirror without the original": (
        lambda ns, m: _out("part.mirror", model=m, plane="plane:z=0", keep_original=False),
        lambda ns: {},
    ),
}
MESH_EDITS: dict[str, Edit] = {
    "mesh.decimate": (lambda ns, m: _out("mesh.decimate", model=m, tol_mm=0.02), lambda ns: {}),
    "mesh.repair": (lambda ns, m: _out("mesh.repair", model=m), lambda ns: {}),
}
MOVES = {"part.mirror without the original": np.diag([1.0, 1.0, -1.0, 1.0])}


def _check(model: Any, ns: str, change: dict[str, Any], move: np.ndarray, rel: float = 1e-6) -> None:
    """Every tag of the plate is where its face went through `move`, with its area less the change (`bore`: a fraction)."""
    bores = _circle(ns, 2.5) + _circle(ns, 3)
    area = {"bore": _outline(ns, 2.5) * 8, "top": 2100 - bores, "right": 240.0, "rim": 30.0}
    turn, scale = move[:3, :3], float(np.linalg.norm(move[:3, 0]))
    for tag, whole in area.items():
        less = change.get(tag, 0.0)
        if less is None:
            assert tag not in model.tags, (tag, model.tags.get(tag))
            continue
        want = whole * (1 + less) if tag == "bore" else whole + less
        if tag == "rim":
            sel = select(model, tag, one=False)
            lines = [np.asarray(model.edge_names()[n]) for n in sel.names]
            assert sum(np.linalg.norm(line[-1] - line[0]) for line in lines) == pytest.approx(want * scale, rel=rel)
            ends = np.vstack(lines) @ turn / scale**2 - move[:3, 3] @ turn / scale**2
            assert np.allclose(ends[:, [0, 2]], [35, 4], atol=1e-3), ends
            continue
        faces = _faces(model, tag)
        assert sum(f.area_mm2 for f in faces) == pytest.approx(want * scale**2, rel=rel), (tag, model.tags[tag])
        for f in faces:
            if tag == "bore":
                assert f.type == "cyl" and f.radius_mm == pytest.approx(2.5 * scale, rel=5e-3)
                off = np.asarray(f.axis_point_mm) - move[:3, 3]
                away = np.linalg.norm(np.cross(off, turn[:, 2] / scale))
                assert away < 0.01  # a mesh axis is fitted through the corners of the polygon
            else:
                normal, at = (turn[:, 2], (0, 0, 4)) if tag == "top" else (turn[:, 0], (35, 0, 0))
                assert f.normal == pytest.approx(normal / scale, abs=1e-6)
                assert float((np.asarray(f.centroid_mm) - turn @ at - move[:3, 3]) @ normal) == pytest.approx(
                    0, abs=1e-3
                )


@pytest.mark.parametrize(
    ("ns", "edit"),
    [
        *((ns, e) for ns in KERNELS for e in EDITS),
        *(("part", e) for e in PART_EDITS),
        *(("mesh", e) for e in MESH_EDITS),
    ],
)
def test_tags_stay_on_their_faces_after_an_edit(tagged: dict[str, Any], ns: str, edit: str) -> None:
    """An edit somewhere else moves no tag; a tag whose face is cut away is dropped, not moved to the cutter's face. The
    requirements select what the tags select: the bore, and the face at x 35."""
    make, change = {**EDITS, **PART_EDITS, **MESH_EDITS}[edit]
    model = make(ns, tagged[ns])
    left = change(ns)
    _check(model, ns, left, MOVES.get(edit, np.eye(4)))
    targets = {i.kind: i.targets for i in model.intents}
    for kind, tag in (("dimension", "bore"), ("fixture", "right")):
        (target,) = targets[kind]
        assert select(model, target, one=False).ids == select(model, tag, one=False).ids


@pytest.mark.parametrize("turn", TURNS)
@pytest.mark.parametrize("ns", KERNELS)
def test_tags_stay_on_their_faces_after_a_move(tagged: dict[str, Any], ns: str, turn: str) -> None:
    """model.transform keeps every tag and requirement on its face, whether it was put there by name, by a direction
    (`top` is faces(normal=+z)) or by a place (`right` and `rim` are near=)."""
    model = _out("model.transform", model=tagged[ns], **TURNS[turn])
    _check(model, ns, {}, _turn(**TURNS[turn]), rel=1e-6)


# Ways to write a selector on a plate 80 x 40 x 10 with a bore; `mark` is a tag on the bore.
FORMS = [
    "all",
    "(all)",
    "faces(all)",
    "(faces(all))",
    "edges()",
    "bodies(all)",
    "vertices(all)",
    "primitive1.top",
    "(primitive1.wall)",
    "faces(type=cyl)",
    "faces(normal=+z)",
    "faces(max=z)",
    "faces(type=plane)-primitive1.top",
    "edges(type=circle)",
    "primitive1.top^primitive1.wall",
    "face(near=(0,0,99))",
    "edge(near=(40,0,5))",
    "body(near=(0,0,0))",
    "bodies(max=x)",
    "vertex(near=(40,20,5))",
    "point(1,2,3)",
    "plane:z=5",
    "plane(primitive1.top)",
    "axis(primitive1.wall)",
    "faces(tag=mark)",
    "mark",
    "(mark)",
    "mark+primitive1.bottom",
]


@pytest.mark.parametrize("ns", KERNELS)
def test_no_way_of_writing_a_selector_gets_lost(ns: str) -> None:
    """Steps that leave the plate as it is, or place it somewhere else. Each selector is a tag, the target of two kinds of
    requirement and a param of two asserts, one of them for an operation without a model param. All of them are there
    afterwards, in an assembly with the part in front, and no reply speaks of a loss."""
    plate = _out(f"{ns}.boolean", a=_box(ns, [80, 40, 10]), b=_pin(ns, 3, 40), op="cut")
    plate = _out("model.tag", model=plate, name="mark", select="primitive1.wall")
    intents = []
    for i, form in enumerate(FORMS):
        alone = f"({form})" if form in ("all", "mark") else form
        intents += [
            Intent(f"seam_{i}", "no_seam", (form,), {}),
            Intent(f"load_{i}", "load", (form,), {"force_n": [0, 0, -1]}),
            Intent(f"wall_{i}", "assert", (), {"op": "measure.thickness", "with": {"region": form}}),
            Intent(f"gap_{i}", "assert", (), {"op": "measure.clearance", "with": {"a": alone, "b": "other"}}),
        ]
    tags = {**plate.tags, **{f"form_{i}": form for i, form in enumerate(FORMS)}}
    plate = plate.evolve(tags=tags, intents=tuple(intents))
    foot, far = _box(ns, [10, 10, 10], (0, 0, -50)), _box(ns, [2, 2, 2], (300, 0, 0))
    laid = [[1, 0, 0, 0], [0, 0, -1, 90], [0, 1, 0, 0], [0, 0, 0, 1]]
    steps: list[tuple[str, dict[str, Any]]] = [
        ("model.tag", {"model": plate, "name": "more", "select": "primitive1.bottom"}),
        ("model.transform", {"model": plate, "rotate_deg": [180, 0, 90], "translate_mm": [3, 0, 0]}),
        (f"{ns}.boolean", {"a": plate, "b": far, "op": "cut"}),
        ("mesh.decimate", {"model": plate, "tol_mm": 0.01})
        if ns == "mesh"
        else ("model.convert", {"model": plate, "to": "mesh"}),
        ("print.plate", {"models": {"top": plate, "foot": foot}}),
        ("asm.create", {"parts": {"top": plate, "foot": foot}, "placements": {"top": laid}}),
    ]
    for step, params in steps:
        with in_process():
            env = execute(step, params)
            envs = [env]
            if env.model().kind == "asm":
                envs.append(execute("model.transform", {"model": env.model(), "rotate_deg": [90, 0, 0]}))
        for env in envs:
            assert env.ok and not [w["msg"] for w in env.warn if "LOST" in w["code"] or "PARTIAL" in w["code"]], step
            assert tags.keys() <= env.model().tags.keys() and len(env.model().intents) == len(intents), step


@pytest.mark.parametrize("ns", KERNELS)
def test_tags_stay_on_their_faces_through_a_conversion(tagged: dict[str, Any], ns: str) -> None:
    """The tessellated plate has polygons for circles (2 deg steps: areas within 1e-3), also when a mesh operation
    tessellates it on the way in. The faceted solid of the mesh has one plane per facet of the bore: the tag means all
    32 of them, not one facet of some bore."""
    if ns == "part":
        _check(_out("model.convert", model=tagged[ns], to="mesh"), ns, {}, np.eye(4), rel=1e-3)
        for op in ("mesh.boolean", "mesh.boolean_exact"):
            cut = _out(op, a=tagged[ns], b=_box("mesh", [10, 10, 4], (-22, 0, 4)), op="cut")
            _check(cut, ns, {"top": -100.0}, np.eye(4), rel=1e-3)
        return
    solid = _out("model.convert", model=tagged[ns], to="brep")
    facets = _faces(solid, "bore")
    assert len(facets) == N and sum(f.area_mm2 for f in facets) == pytest.approx(_outline(ns, 2.5) * 8)
    assert max(math.hypot(*f.centroid_mm[:2]) for f in facets) < 2.5
    assert sum(f.area_mm2 for f in _faces(solid, "top")) == pytest.approx(2100 - _circle(ns, 2.5) - _circle(ns, 3))


TO_MESH: dict[str, Callable[[Any], tuple[str, dict[str, Any]]]] = {
    "model.convert": lambda m: ("model.convert", {"model": m, "to": "mesh"}),
    "print.place": lambda m: ("print.place", {"model": m}),
    "a cut": lambda m: ("mesh.boolean", {"a": m, "b": _box("mesh", [4, 4, 40], (-20, -10, 0)), "op": "cut"}),
}


@pytest.mark.parametrize("way", TO_MESH)
def test_rims_and_corners_go_into_the_mesh(way: str) -> None:
    """A round channel nicks a bore d 6. The seam of the bore cuts the rim that is left into two arcs in the exact part; a
    mesh has it in one piece, and it has no names for corners. Tags on the rim, on a corner and on all rims stay. The one on
    a single arc is lost with a warning: it does not grow to the whole rim."""
    plate = _out("part.primitive", shape="box", size_mm=[60, 36, 14], feature="plate")
    bore = _out("part.primitive", shape="cylinder", r_mm=3, h_mm=90, feature="bore")
    channel = _out("part.primitive", shape="cylinder", r_mm=5, h_mm=200, feature="channel")
    channel = _out("model.transform", model=channel, rotate_deg=[0, 90, 0], translate_mm=[0, 7.5, 5.4])
    part = _out("part.boolean", a=plate, b=_out("model.transform", model=bore, translate_mm=[18, 14.8, 0]), op="cut")
    part = _out("part.boolean", a=part, b=channel, op="cut")
    arcs = {n: part.edge_props(i) for i, n in enumerate(part.edge_name_list()) if n.startswith("bore.wall^plate.top~1")}
    assert sorted(arcs) == ["bore.wall^plate.top~1~~1", "bore.wall^plate.top~1~~2"]
    for name, select_ in {
        "rim": "bore.wall^plate.top~1",
        "arc": "bore.wall^plate.top~1~~2",
        "corner": "vertex(near=(30, -18, 7))",
        "rims": "edges(type=circle)",
    }.items():
        part = _out("model.tag", model=part, name=name, select=select_)
    op, params = TO_MESH[way](part)
    with in_process():
        env = execute(op, params)
    mesh = env.model()
    assert [w["msg"] for w in env.warn if w["code"] == "W_TAG_LOST"] == [
        f"{op}: tag arc lost: merged with another edge"
    ]
    lines = [np.asarray(mesh.edge_names()[n]) for n in select(mesh, "rim", one=False).names]
    length = sum(float(np.linalg.norm(np.diff(line, axis=0), axis=1).sum()) for line in lines)
    assert length == pytest.approx(sum(p.length_mm for p in arcs.values()), rel=2e-3)
    assert len(select(mesh, "rims", one=False).names) == len(select(part, "rims", one=False).names) - 1
    lo, hi = mesh.bbox()
    assert mesh.arrays()[0][select(mesh, "corner").ids[0]] == pytest.approx((hi[0], lo[1], hi[2]), abs=1e-6)


@pytest.mark.parametrize("ns", KERNELS)
def test_two_rims_of_the_same_faces_keep_their_names_in_the_store(ns: str, tmp_path: Path) -> None:
    """The ends of a handle meet the top of a plate in two rims, 30 mm apart, that join the same two faces. The part is
    turned by odd angles, stored and read again, three times over: rim ~~1 is where the turn took it. A selector that
    counts the edges (nth=) picks the same one on the model that was read as on the one that was stored."""

    def centre(line: Any) -> np.ndarray:
        line = np.asarray(line)
        long = np.linalg.norm(np.diff(line, axis=0), axis=1)
        return np.asarray((line[:-1] + line[1:]).T @ long / 2 / long.sum())

    ring = _out(f"{ns}.primitive", shape="torus", r_mm=15, minor_r_mm=4)
    handle = _out("model.transform", model=ring, rotate_deg=[0, 90, 3], translate_mm=[0, 0, 5])
    part = _out(f"{ns}.boolean", a=_box(ns, [60, 60, 10]), b=handle, op="union")
    for k, turn in enumerate(([37, 20, 123], [90, 180, 251], [0, 20, 77])):
        there = _out("model.transform", model=part, rotate_deg=turn)
        there.save(tmp_path / f"m{k}")
        again = type(there).load(tmp_path / f"m{k}")
        before, after = part.edge_names(), again.edge_names()
        rims = [name for name in before if "~~" in name and "top" in name]
        assert len(rims) == 2
        back = np.linalg.inv(matrix(rotate_deg=turn)[:3, :3])
        for rim in rims:
            assert back @ centre(after[rim]) == pytest.approx(centre(before[rim]), abs=0.01), (rim, turn)
        for i in range(len(before)):
            assert (
                select(again, f"edges(nth={i})", one=False).names == select(there, f"edges(nth={i})", one=False).names
            )
        part = again


@pytest.mark.parametrize("ns", KERNELS)
def test_long_edges_close_together_keep_their_tags(ns: str) -> None:
    """A cable channel, 100 mm long and 5 mm wide, meets the top of a plate in two long edges between the same two faces. A
    tag and a requirement on the one at y 7.5 stay on it, whatever is done to the plate, and so does the tag on the outer
    rim of an O-ring groove 2 mm wide: 5 mm are far apart, however long the edges are."""
    channel = _pin(ns, 2.5, 100)
    channel = _out("model.transform", model=channel, rotate_deg=[0, 90, 0], translate_mm=[0, 5, 5])
    ring = _out(f"{ns}.primitive", shape="torus", r_mm=12, minor_r_mm=1)
    ring = _out("model.transform", model=ring, translate_mm=[0, -15, 5])
    plate = _out(f"{ns}.boolean", a=_box(ns, [130, 60, 10]), b=[channel, ring], op="cut")
    plate = _out("model.tag", model=plate, name="lip", select="edge(near=(0, 7.5, 5))")
    plate = _out("model.tag", model=plate, name="seat", select="edge(near=(-13, -15, 5))")
    plate = _out("model.intent", model=plate, kind="no_seam", targets=["lip"], id="smooth")

    def lines(model: Any, tag: str) -> np.ndarray:
        return np.vstack([np.asarray(model.edge_names()[n]) for n in select(model, tag, one=False).names])

    for step, params, move in (
        ("model.tag", {"model": plate, "name": "floor", "select": "faces(normal=-z)"}, {}),
        ("model.intent", {"model": plate, "kind": "no_seam", "targets": ["faces(normal=-z)"]}, {}),
        ("model.transform", {"model": plate}, {"translate_mm": [3, 0, 0]}),
        ("model.transform", {"model": plate}, {"rotate_deg": [0, 0, 160]}),
        (f"{ns}.boolean", {"a": plate, "b": _pin(ns, 2, 30, (55, -20, 0)), "op": "cut"}, {}),
        ("mesh.boolean", {"a": plate, "b": _pin("mesh", 2, 30, (55, -20, 0)), "op": "cut"}, {}),
    ):
        with in_process():
            env = execute(step, params | move)
        assert "lost" not in env.summary and not [w for w in env.warn if "LOST" in w["code"]], (step, env.warn)
        model, m4 = env.model(), _turn(**move)
        lip, seat = ((lines(model, tag) - m4[:3, 3]) @ m4[:3, :3] for tag in ("lip", "seat"))
        assert np.allclose(lip[:, 1:], (7.5, 5), atol=0.02) and np.ptp(lip[:, 0]) == pytest.approx(100, abs=0.01), step
        assert np.allclose(np.hypot(seat[:, 0], seat[:, 1] + 15), 13, atol=0.02), step
        smooth = next(i for i in model.intents if i.id == "smooth")
        assert select(model, smooth.targets[0], one=False).ids == select(model, "lip", one=False).ids


def test_an_edge_does_not_grow_where_faces_only_touch() -> None:
    """A bore d 6 that just touches the top of the block. The mesh joins the two halves of its wall a second time, along the
    line where it touches (z 18): the tag stays on the edge between them, the line at x -2, z 15."""
    tool = _out("model.transform", model=_pin("part", 3, 60), rotate_deg=[90, 0, 0], translate_mm=[-5, 0, 15])
    part = _out("part.boolean", a=_box("part", [60, 14, 36]), b=tool, op="cut")
    part = _out("model.tag", model=part, name="seam", select="primitive1.wall~1^primitive1.wall~2")
    mesh = _out("model.convert", model=part, to="mesh")
    lines = {n: np.asarray(line) for n, line in mesh.edge_names().items() if n.count("wall") == 2}
    assert len(lines) == 2
    (name,) = select(mesh, "seam", one=False).names
    assert np.allclose(lines[name][:, [0, 2]], [-2, 15])


@pytest.mark.parametrize(("ns", "file"), [("part", "plate.step"), ("mesh", "plate.3mf")])
def test_tags_stay_on_their_faces_through_a_file(tagged: dict[str, Any], ns: str, file: str, ws: Any) -> None:
    """Turned over, written and read back: names, tags and requirements come with the file, on the same faces."""
    call("io.write", model=_out("model.transform", model=tagged[ns], **TURNS["turned over"]), path=file)
    model = _out("io.read", path=file)
    _check(model, ns, {}, _turn(**TURNS["turned over"]), rel=1e-6)
    assert [i.kind for i in model.intents] == ["dimension", "fixture"]


@pytest.mark.parametrize("ns", KERNELS)
def test_a_part_laid_on_its_side_keeps_tags_and_requirements(tagged: dict[str, Any], ns: str) -> None:
    """model.align turns the face at x 35 down: `top` (faces(normal=+z) before) now points sideways, and the face with
    the normal +z is the one at x -35."""
    model = _out("model.align", model=tagged[ns], face="right")
    assert [f.normal for f in _faces(model, "right")] == [pytest.approx((0, 0, -1), abs=1e-9)]
    (top,) = _faces(model, "top")
    assert abs(top.normal[2]) < 1e-9 and top.area_mm2 == pytest.approx(2100 - _circle(ns, 2.5) - _circle(ns, 3))


@pytest.mark.parametrize("op", BOOLEANS)
def test_a_requirement_is_not_met_by_another_hole(op: str) -> None:
    """A d 5 bore has to be d 9 (check.intent: fail). An unrelated d 9 hole is drilled further left: still a fail, with
    5 mm. The other way round, a d 9 bore still passes after a d 5 hole was drilled further left."""
    ns = op.split(".")[0]
    size = {"nominal_mm": 9, "plus_mm": 0.1, "minus_mm": 0.1}
    for r_bore, r_other, verdict in ((2.5, 4.5, "fail"), (4.5, 2.5, "pass")):
        part = _out(op, a=_box(ns, [70, 30, 8]), b=_pin(ns, r_bore, 30), op="cut")
        part = _out("model.tag", model=part, name="pivot", select="primitive1.wall")
        part = _out("model.intent", model=part, kind="dimension", targets=["pivot"], params=size, save_as="part")
        with in_process():
            env = execute(op, {"a": part, "b": _pin(ns, r_other, 30, (-24, 0, 0)), "op": "cut", "save_as": "drilled"})
            check = execute("check.intent", {"model": env.models["out"]})
        assert not env.warn and check.verdict == verdict, (r_bore, check.summary)
        (face,) = _faces(env.model(), "pivot")
        assert face.radius_mm == pytest.approx(r_bore, rel=5e-3) and abs(face.axis_point_mm[0]) < 0.01


@pytest.mark.parametrize("region", ["name", "face(near=(0, 18, 0))", "thin", "faces(type=cyl, max=y)"])
@pytest.mark.parametrize("ns", KERNELS)
def test_an_assertion_about_a_face_stays_on_it(ns: str, region: str, ws: Any) -> None:
    """The wall round a d 8 bore, 2 mm from the edge of the plate, has to be 5 mm thick: a requirement of kind assert, which
    names the bore in the params of measure.thickness. It fails, and goes on failing with 2 mm after an unrelated bore was
    drilled further left, after a move and after a half turn, however the bore was named."""
    plate = _box(ns, [80, 40, 20])
    part = _out(f"{ns}.boolean", a=plate, b=[_pin(ns, 4, 60, (0, 14, 0)), _pin(ns, 4, 60, (30, 0, 0))], op="cut")
    part = _out("model.tag", model=part, name="thin", select=_face_at(part, 0, 14))
    call_ = {"region": _face_at(part, 0, 14) if region == "name" else region, "method": "ray"}
    params = {"op": "measure.thickness", "with": call_, "assert": ["min_mm >= 5"]}
    part = _out("model.intent", model=part, kind="assert", targets=[], params=params, id="wall")
    models = {
        "as made": part,
        "drilled": _out(f"{ns}.boolean", a=part, b=_pin(ns, 4, 60, (-30, 0, 0)), op="cut"),
        "moved": _out("model.transform", model=part, translate_mm=[100, 0, 0]),
        "turned": _out("model.transform", model=part, rotate_deg=[0, 0, 180]),
    }
    for how, model in models.items():
        check = call("check.intent", model=model)
        assert check.verdict == "fail" and check.checks[0].value == pytest.approx(2, abs=0.02), (how, check.summary)


@pytest.mark.parametrize("ns", KERNELS)
def test_a_filter_in_a_requirement_is_a_rule_for_new_faces(ns: str, ws: Any) -> None:
    """There have to be two bores in the plate, or one, and the walls round them have to be 3 mm thick: faces(type=cyl), in an
    assert that counts, in one that measures and in a min_wall. One more bore is drilled 1 mm from the edge. It is one of
    them: all three fail. A tag that was set with the same filter means the bores it found."""
    for places in ((-20, 20), (20,)):
        _check_a_rule(ns, [_pin(ns, 3, 40, (x, 0, 0)) for x in places])


def _check_a_rule(ns: str, pins: list[Any]) -> None:
    part = _out(f"{ns}.boolean", a=_box(ns, [80, 40, 8]), b=pins, op="cut")
    part = _out("model.tag", model=part, name="found", select="faces(type=cyl)")
    walls = {"region": "faces(type=cyl)", "method": "ray"}
    for name, asks, with_, expr in (
        ("count", "model.faces", {"select": "faces(type=cyl)"}, f"n == {len(pins)}"),
        ("walls", "measure.thickness", walls, "min_mm >= 3"),
    ):
        params = {"op": asks, "with": with_, "assert": [expr]}
        part = _out("model.intent", model=part, kind="assert", targets=[], params=params, id=name)
    part = _out("model.intent", model=part, kind="min_wall", targets=["faces(type=cyl)"], params={"min_mm": 3})
    assert call("check.intent", model=part).data["passed"] == 3
    with in_process():
        env = execute(f"{ns}.boolean", {"a": part, "b": _pin(ns, 3, 40, (0, 16, 0)), "op": "cut"})
    assert not env.warn
    for model in (env.model(), _out("model.transform", model=env.model(), rotate_deg=[0, 0, 30])):
        rows = {row[0]: row[2:5] for row in call("check.intent", model=model).data["intents"]["rows"]}
        assert {k: v[0] for k, v in rows.items()} == {"count": "fail", "walls": "fail", "min_wall_1": "fail"}
        assert rows["count"][1] == len(pins) + 1 and rows["min_wall_1"][1] == pytest.approx(1, abs=0.02)
        assert len(_faces(model, "found")) == len(pins)


@pytest.mark.parametrize("order", ["plate first", "lug first"])
@pytest.mark.parametrize("op", BOOLEANS)
def test_a_rule_does_not_depend_on_the_order_of_a_union(op: str, order: str, ws: Any) -> None:
    """The walls round the bores of a plate have to be 3 mm thick, faces(type=cyl), and there has to be one bore. A lug with a
    bore 1 mm from its edge is united with it: both rules fail, whether the plate is a or b, and so does the one that the
    lug brings (two bores on it at least). A tool is no part of the result: what a pin asks about its own wall stays on
    this wall, also when it drills a plate with a second bore."""
    ns = op.split(".")[0]

    def drilled(size: list[float], at: float, bore: float, feature: str) -> Any:
        block = _out(f"{ns}.primitive", shape="box", size_mm=size, feature=feature)
        block = _out("model.transform", model=block, translate_mm=[at, 0, 0])
        return _out(op, a=block, b=_pin(ns, 3, 40, (bore, 0, 0)), op="cut")

    def count(n: str) -> dict[str, Any]:
        params = {"op": "model.faces", "with": {"select": "faces(type=cyl)"}, "assert": [f"n {n}"]}
        return {"kind": "assert", "targets": [], "params": params}

    plate, lug = drilled([60, 40, 8], 0, 0, "plate"), drilled([20, 20, 8], 39.5, 45.5, "lug")
    plate = _out("model.intent", model=plate, **count("== 1"), id="one")
    walls: dict[str, Any] = {"kind": "min_wall", "targets": ["faces(type=cyl)"]}
    plate = _out("model.intent", model=plate, **walls, params={"min_mm": 3}, id="walls")
    lug = _out("model.intent", model=lug, **count(">= 2"), id="two")
    a, b = (plate, lug) if order == "plate first" else (lug, plate)
    with in_process():
        env = execute(op, {"a": a, "b": b, "op": "union"})
    assert not env.warn
    rows = {row[0]: row[2:4] for row in call("check.intent", model=env.model()).data["intents"]["rows"]}
    assert rows == {"one": ["fail", 2], "two": ["pass", 2], "walls": ["fail", pytest.approx(1, abs=0.02)]}
    pin = _out("model.intent", model=_pin(ns, 3, 40, (-20, 0, 0)), **walls, params={"min_mm": 3}, id="own")
    with in_process():
        env = execute(op, {"a": plate, "b": pin, "op": "cut"})
    own = next(i for i in env.model().intents if i.id == "own")
    assert not env.warn and [f.axis_point_mm[0] for f in _faces(env.model(), own.targets[0])] == [
        pytest.approx(-20, abs=0.01)
    ]


@pytest.mark.parametrize("ns", KERNELS)
def test_a_requirement_that_stays_on_its_faces_names_the_new_ones(ns: str) -> None:
    """A load on the top of a plate, a support in its bore, its height, and the diameter of the bore, all picked by filters. A
    post with a top of its own and a second bore match them, too. More faces would make another load, another support and
    another size of them: they stay on the faces they were put on, and the reply says which new faces match. It says the
    same when the plate is the second operand."""
    part = _out(f"{ns}.boolean", a=_box(ns, [80, 40, 8]), b=_pin(ns, 3, 40, (-20, 0, 0)), op="cut")
    radius = {"op": "measure.radius", "with": {"entity": "faces(type=cyl)"}, "assert": ["radius_mm <= 3.01"]}
    for kind, targets, params, name in (
        ("load", ["faces(normal=+z)"], {"force_n": [0, 0, -9]}, "press"),
        ("fixture", ["faces(type=cyl)"], {}, "hold"),
        ("dimension", ["faces(max=z)", "faces(min=z)"], {}, "height"),
        ("assert", [], radius, "bore"),
        ("bed_face", ["primitive1.bottom"], {}, "bed"),
    ):
        part = _out("model.intent", model=part, kind=kind, targets=targets, params=params, id=name)
    post = _out(f"{ns}.primitive", shape="cylinder", r_mm=5, h_mm=20, feature="post", **KERNELS[ns])
    post = _out("model.transform", model=post, translate_mm=[25, 0, 7])
    post = _out(
        "model.intent", model=post, kind="min_wall", targets=["faces(type=cyl)"], params={"min_mm": 2}, id="own"
    )
    for operands, whose in (({"a": part, "b": post}, ""), ({"a": post, "b": part}, " of b")):
        with in_process():
            env = execute(f"{ns}.boolean", {**operands, "op": "union"})
            again = execute("model.transform", {"model": env.model(), "translate_mm": [1, 0, 0]})
        (warning,) = env.warn
        assert warning["code"] == "W_INTENT_PARTIAL" and env.summary.endswith("(intent partial)")
        assert warning["msg"] == f"{ns}.boolean: " + "; ".join(
            f"intent {name}{whose} does not cover post.{face}, a new face that matches {text}"
            for name, face, text in (
                ("press", "top", "faces(normal=+z)"),
                ("hold", "wall", "faces(type=cyl)"),
                ("height", "top", "faces(max=z)"),
                ("bore", "wall", "faces(type=cyl)"),
            )
        )
        model = env.model()
        stored = {i.id: i for i in model.intents}
        assert [f.name for f in _faces(model, stored["press"].targets[0])] == ["primitive1.top"]
        height = [f.name for t in stored["height"].targets for f in _faces(model, t)]
        assert height == ["primitive1.top", "primitive1.bottom"]
        for text in (stored["hold"].targets[0], stored["bore"].params["with"]["entity"]):
            assert [f.name for f in _faces(model, text)] == ["primitive1.wall"]
        assert stored["own"].targets == ("faces(type=cyl)",)  # a min_wall looks at every face
        assert not again.warn  # it was said once


@op("x.tagstest.drill", version="0.1.0", produces="any", returns={"holes": Metric("count", "holes drilled")})
def _drill(ctx: Ctx, model: ModelRef, slot_mm: NonNegLength = 0.0) -> Result:
    """Drill a d 9 hole at x -24 with a nested boolean, then saw a slot (test op).

    Args:
        model: the part.
        slot_mm: width of the slot; 0: none.
    """
    ns = {"brep": "part"}.get(ctx.load(model).kind, "mesh")

    def tool(shape: dict[str, Any], x: float) -> Any:
        made = ctx.call(f"{ns}.primitive", **shape).models["out"]
        return ctx.call("model.transform", model=made, translate_mm=[x, 0, 0]).models["out"]

    out = ctx.call(f"{ns}.boolean", a=model, b=tool({"shape": "cylinder", "r_mm": 4.5, "h_mm": 30}, -24), op="cut")
    if slot_mm:
        saw = tool({"shape": "box", "size_mm": [10, slot_mm, 30]}, 35)
        out = ctx.call(f"{ns}.boolean", a=out.models["out"], b=saw, op="cut")
    return Result(data={"holes": 1}, models={"out": out.models["out"]})


@pytest.mark.parametrize("ns", KERNELS)
def test_an_operation_made_of_others_gives_the_same_answer_twice(ns: str, ws: Any) -> None:
    """A d 5 bore has to be d 9 (fail). An operation of a plugin drills an unrelated d 9 hole further left with a nested
    boolean and does something else after it, or nothing. When it is called again, the answer of the nested boolean is
    in the store: the tag and the requirement are still on the d 5 bore, and there is one of each."""
    size = {"nominal_mm": 9, "plus_mm": 0.1, "minus_mm": 0.1}
    part = _out(f"{ns}.boolean", a=_box(ns, [70, 30, 8]), b=[_pin(ns, 2.5, 30), _pin(ns, 3, 30, (20, 0, 0))], op="cut")
    part = _out("model.tag", model=part, name="pivot", select=_face_at(part, 0, 0))
    params = {"model": part, "kind": "dimension", "targets": [_face_at(part, 0, 0)], "params": size, "id": "size"}
    with in_process():
        assert execute("model.intent", {**params, "save_as": "part"}).ok
        for slot in (0, 2, 3, 0):
            env = execute("x.tagstest.drill", {"model": "part", "slot_mm": slot, "save_as": "drilled"})
            model = env.model()
            assert not env.warn and list(model.tags) == ["pivot"] and [i.id for i in model.intents] == ["size"], slot
            (face,) = _faces(model, "pivot")
            assert face.radius_mm == pytest.approx(2.5, rel=5e-3) and abs(face.axis_point_mm[0]) < 0.01, slot
            assert select(model, model.intents[0].targets[0], one=False).ids == select(model, "pivot", one=False).ids
            assert execute("check.intent", {"model": env.models["out"]}).verdict == "fail"


@op("x.tagstest.look", version="0.1.0", produces=None, returns={"n": Metric("count", "one")})
def _look(ctx: Ctx, model: ModelRef, which: str, note_mm: NonNegLength = 0.0) -> Result:
    """Ask another operation about the part (test op).

    Args:
        model: the part.
        which: the operation.
        note_mm: nothing, only another call.
    """
    params = {"depth_mm": 0.5, "stepover_mm": 5, "tool": "tool:endmill_6"} if which == "cam.face" else {}
    ctx.call(which, model=model, **params)
    return Result(data={"n": 1})


@op("x.tagstest.rework", version="0.1.0", produces="mesh", returns={"holes": Metric("count", "holes drilled")})
def _rework(ctx: Ctx, model: ModelRef, first: str, note_mm: NonNegLength = 0.0) -> Result:
    """Work on the part with the kernel, then drill it with a nested boolean (test op).

    Args:
        model: the part.
        first: what is done before the nested call.
        note_mm: nothing, only another call.
    """
    part: Any = ctx.load(model)
    plug, saw, step = _box("mesh", [12, 12, 8], (-20, 0, 0)), _box("mesh", [4, 60, 60], (35, 0, 0)), {"feature": "own"}
    if first == "filled":
        part = part.boolean(plug, "union", **step)
    elif first == "sawn":
        part = part.boolean(saw, "cut", **step)
    elif first == "stripped":
        part = part.evolve(tags={}, intents=())
    elif first == "halved, then sawn":
        half = ctx.call("mesh.split", model=part, plane="plane:x=33").models["below"]
        part = half.evolve(tags={}, intents=()).boolean(saw, "cut", **step)
    elif first == "in a nested operation":
        return ctx.call("x.tagstest.rework", model=part.boolean(plug, "union", **step), first="nothing")
    pin = _pin("mesh", 4.5, 30, (30, 0, 0))
    return Result(data={"holes": 1}, models={"out": ctx.call("mesh.boolean", a=part, b=pin, op="cut").models["out"]})


@pytest.mark.parametrize("first", ["filled", "sawn", "stripped", "halved, then sawn", "in a nested operation"])
def test_an_operation_that_works_on_the_part_itself_gives_the_same_answer_twice(ws: Any, first: str) -> None:
    """A plate with bores d 5 at x -20 and d 6 at x 0, a tag on each, and the first one must be d 6 (fail). An operation of
    a plugin changes the part with the kernel, whose results have no tags, and drills with a nested boolean. That answer is
    in the store the second time, without the way back to the part: `left` would be on the bore at x 0 then, `middle` on the
    new one, and the requirement would pass. A bore that is filled is lost every time."""
    pins = [_pin("mesh", 2.5, 30, (-20, 0, 0)), _pin("mesh", 3, 30)]
    part = _out("mesh.boolean", a=_box("mesh", [70, 30, 8]), b=pins, op="cut")
    for name, x in (("left", -20), ("middle", 0)):
        part = _out("model.tag", model=part, name=name, select=_face_at(part, x, 0))
    size = {"nominal_mm": 6, "plus_mm": 0.1, "minus_mm": 0.1}
    part = _out("model.intent", model=part, kind="dimension", targets=["left"], params=size, id="size")
    gone = first in ("filled", "in a nested operation")
    with in_process():
        execute("model.transform", {"model": part, "save_as": "part"})
        for note in (1, 2, 3):
            ws._models.clear()  # as in a new process
            ws._in_use.clear()
            env = execute("x.tagstest.rework", {"model": "part", "first": first, "note_mm": note, "save_as": "out"})
            places = {t: round(_faces(env.model(), t)[0].axis_point_mm[0]) for t in env.model().tags}
            assert places == ({"middle": 0} if gone else {"left": -20, "middle": 0}), (note, env.warn)
            assert ("lost" in env.summary) == gone, (note, env.summary)
            check = execute("check.intent", {"model": env.models["out"]})
            assert check.verdict == ("incomplete" if gone else "fail"), (note, check.summary)


@op("x.tagstest.by_name", version="0.1.0", produces="any", returns={"n": Metric("count", "one")})
def _by_name(ctx: Ctx, model: ModelRef, fill: bool, drill: bool, nested: bool = False) -> Result:
    """Work with saved models, as a script does, and return the last one (test op).

    Args:
        model: the part.
        fill: fill the hole at x -20.
        drill: drill a d 9 hole at x 30.
        nested: drill with a nested call.
    """
    ns = {"brep": "part"}.get(ctx.load(model).kind, "mesh")
    if fill:
        cad.call(f"{ns}.boolean", a=model, b=_box(ns, [12, 12, 8], (-20, 0, 0)), op="union", save_as="step")
    if drill and nested:
        params = {"a": cad.load("step" if fill else model), "b": _pin(ns, 4.5, 30, (30, 0, 0)), "op": "cut"}
        return Result(data={"n": 1}, models={"out": ctx.call(f"{ns}.boolean", **params).models["out"]})
    if drill:
        cad.call(
            f"{ns}.boolean", a="step" if fill else model, b=_pin(ns, 4.5, 30, (30, 0, 0)), op="cut", save_as="step"
        )
    return Result(data={"n": 1}, models={"out": cad.load("step")})


@pytest.mark.parametrize("ns", KERNELS)
def test_a_result_that_was_read_from_the_workspace_has_its_own_tags(ns: str, ws: Any) -> None:
    """An operation of a plugin works by names: the calls inside follow the tags of the part, and the result is read from the
    workspace. It has the right tags then, and nobody knows its way back to the part: the tags of the part are not put on
    it once more by the names of their faces, which can be other ones by now. The tag on the filled bore is lost."""
    pins = [_pin(ns, 2.5, 30, (-20, 0, 0)), _pin(ns, 3, 30)]
    part = _out(f"{ns}.boolean", a=_box(ns, [70, 30, 8]), b=pins, op="cut")
    for name, x in (("left", -20), ("middle", 0)):
        part = _out("model.tag", model=part, name=name, select=_face_at(part, x, 0))
    size = {"nominal_mm": 6, "plus_mm": 0.1, "minus_mm": 0.1}
    part = _out("model.intent", model=part, kind="dimension", targets=["left"], params=size, id="size")
    with in_process():
        execute("model.transform", {"model": part, "save_as": "part"})
        for fill, drill, nested in (
            (False, True, False),
            (True, False, False),
            (True, True, False),
            (True, True, True),
        ):
            params = {"fill": fill, "drill": drill, "nested": nested}
            env = execute("x.tagstest.by_name", {"model": "part", **params, "save_as": "out"})
            places = {t: round(_faces(env.model(), t)[0].axis_point_mm[0]) for t in env.model().tags}
            assert places == ({"middle": 0} if fill else {"left": -20, "middle": 0}), (fill, drill)
            assert [i.targets for i in env.model().intents] == ([] if fill else [("left",)])
            lost = [w["msg"] for w in env.warn if "LOST" in w["code"] and not w.get("resolved")]
            name = "x.tagstest.by_name"
            assert lost == (
                [f"{name}: tag left no longer resolves", f"{name}: intent size removed (target left gone)"]
                if fill
                else []
            )


@op("x.tagstest.mixed", version="0.1.0", produces="mesh", returns={"n": Metric("count", "one")})
def _mixed(ctx: Ctx, model: ModelRef, how: str, note_mm: NonNegLength = 0.0) -> Result:
    """Fill the hole at x -20 with a call, then drill with the kernel (test op).

    Args:
        model: the part.
        how: which kind of call fills the hole.
        note_mm: nothing, only another call.
    """
    ctx.load(model)
    fill = {"a": model, "b": _box("mesh", [12, 12, 8], (-20, 0, 0)), "op": "union"}
    if how == "saved":
        cad.call("mesh.boolean", **fill, save_as="step")
        part = cad.load("step")
    else:
        part = (
            cad.call("mesh.boolean", **fill).model()
            if how == "called"
            else ctx.call("mesh.boolean", **fill).models["out"]
        )
    drill = _pin("mesh", 4.5, 30, (30, 0, 0))
    return Result(data={"n": 1}, models={"out": part.boolean(drill, "cut", feature="own")})


@pytest.mark.parametrize("how", ["saved", "called", "nested"])
def test_a_kernel_step_on_a_saved_model_loses_no_tag_silently(ws: Any, how: str) -> None:
    """An operation of a plugin reads the part, fills the bore at x -20 with a call that has its result saved, and drills it
    with the kernel. That drops the tags, and nobody knows the way back to the part any more: all of them are lost, with
    a warning. By the names of the faces `left` would be on the bore at x 0 now, `middle` on the new one, and a size
    that is wrong would pass. With ctx.call the way back is known, and `middle` stays."""
    pins = [_pin("mesh", 2.5, 30, (-20, 0, 0)), _pin("mesh", 3, 30)]
    part = _out("mesh.boolean", a=_box("mesh", [70, 30, 8]), b=pins, op="cut")
    for name, x in (("left", -20), ("middle", 0)):
        part = _out("model.tag", model=part, name=name, select=_face_at(part, x, 0))
    size = {"nominal_mm": 6, "plus_mm": 0.1, "minus_mm": 0.1}
    part = _out("model.intent", model=part, kind="dimension", targets=["left"], params=size, id="size")
    with in_process():
        execute("model.transform", {"model": part, "save_as": "part"})
        for note in (1, 2):
            env = execute("x.tagstest.mixed", {"model": "part", "how": how, "note_mm": note, "save_as": "out"})
            places = {t: round(_faces(env.model(), t)[0].axis_point_mm[0]) for t in env.model().tags}
            assert places == ({"middle": 0} if how == "nested" else {}), note
            assert env.summary.endswith("(tag lost, intent lost)") and not env.model().intents, note


def test_a_part_that_is_read_twice_in_one_call_is_one_part(ws: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """An operation that works with many models: when it cuts the part at last, the part is no longer among the models kept
    in memory and is read again. It is still the part that the operation read first, so its tag follows."""
    from cad_for_ai.core import workspace

    monkeypatch.setattr(workspace, "_MODELS_KEPT", 1)
    part = _out("mesh.boolean", a=_box("mesh", [70, 30, 8]), b=_pin("mesh", 2.5, 30), op="cut")
    with in_process():
        execute("model.tag", {"model": part, "name": "pivot", "select": "primitive1.wall", "save_as": "part"})
        env = execute("x.tagstest.drill", {"model": "part", "save_as": "drilled"})
    (face,) = _faces(env.model(), "pivot")
    assert not env.warn and face.radius_mm == pytest.approx(2.5, rel=5e-3)


def test_a_nested_call_without_tags_is_still_answered_from_the_store(ws: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only a nested call whose input has tags or requirements, or was made from a part with some, runs again; the others
    take the stored answer. So do calls whose result takes no tags from the part: a tool path, a drawing."""
    from cad_for_ai.core import execute as runtime

    ran: list[str] = []
    dispatch = runtime._dispatch
    monkeypatch.setattr(runtime, "_dispatch", lambda spec, *a: (ran.append(spec.name), dispatch(spec, *a))[1])
    plain = _box("mesh", [70, 30, 8])
    with in_process():
        execute("model.tag", {"model": plain, "name": "lid", "select": "primitive1.top", "save_as": "tagged"})
        execute("model.transform", {"model": plain, "save_as": "plain"})
        for name, again in (("plain", []), ("tagged", ["mesh.boolean"])):
            for _ in range(2):
                ran.clear()
                assert execute("x.tagstest.drill", {"model": name, "save_as": "drilled"}).ok
            assert ran == ["x.tagstest.drill", *again]
            for note in (1, 2):
                ran.clear()
                params = {"model": name, "first": "sawn", "note_mm": note, "save_as": "out"}
                assert execute("x.tagstest.rework", params).ok
            assert ran == ["x.tagstest.rework", *again]
        for which in ("cam.face", "draw.views"):
            for note in (1, 2):
                ran.clear()
                assert execute("x.tagstest.look", {"model": "tagged", "which": which, "note_mm": note}).ok
            assert ran == ["x.tagstest.look"]


def _of_the_tool(op: str, housing: Any, tool: Any) -> tuple[Any, list[str], list[str]]:
    """The housing less the tool, and the warnings about lost records: critical ones, resolved ones."""
    with in_process():
        env = execute(op, {"a": housing, "b": tool, "op": "cut"})
    lost = [w for w in env.warn if w["code"] in ("W_TAG_LOST", "W_INTENT_LOST")]
    assert ("lost" in env.summary) == any(not w.get("resolved") for w in lost)
    return env.model(), *([w["msg"] for w in lost if bool(w.get("resolved")) == r] for r in (False, True))


@pytest.mark.parametrize("named", [False, True], ids=["objects", "names"])
@pytest.mark.parametrize("op", BOOLEANS)
def test_what_the_tool_loses_is_not_blamed_on_the_part(op: str, named: bool, ws: Any) -> None:
    """A housing is cut with its insert. Both have a tag `lid` and a requirement `flat` on their tops. The housing keeps
    its own, so the summary names no loss; the warnings are marked as resolved and say that they are about b. A tag that
    only the insert has is lost, and the warning says whose it was. The same whether b is given by name or not."""
    ns = op.split(".")[0]
    parts = {"housing": _box(ns, [40, 20, 10]), "insert": _box(ns, [10, 10, 10], (14, 0, 6))}
    for name, model in parts.items():
        model = _out("model.tag", model=model, name="lid", select="primitive1.top")
        model = _out("model.intent", model=model, kind="no_seam", targets=["lid"], id="flat")
        if name == "insert":
            model = _out("model.tag", model=model, name="grip", select="primitive1.top")
        with in_process():
            assert execute("model.transform", {"model": model, "save_as": name}).ok
        parts[name] = model
    insert = "insert" if named else parts["insert"]
    out, critical, resolved = _of_the_tool(op, "housing", insert)
    assert dict(out.tags) == {"lid": "primitive1.top"} and [i.id for i in out.intents] == ["flat"]
    (top,) = _faces(out, "lid")
    assert top.centroid_mm[2] == pytest.approx(5) and top.area_mm2 == pytest.approx(800 - 100)
    assert critical == [f"{op}: tag grip of b no longer resolves"]
    assert resolved == [
        f"{op}: tag lid of b no longer resolves",
        f"{op}: intent flat of b removed (target lid gone)",
    ]


@pytest.mark.parametrize("op", BOOLEANS)
def test_what_is_about_all_of_a_tool_stays_with_the_tool(op: str) -> None:
    """An insert weighs 2 g at most, has a size and a volume, and tags on all of it. It cuts its pocket into a housing, and
    none of this goes on the housing. The warnings are marked as resolved. What the insert asks about its bottom is about
    the floor of the pocket now. United with the housing it brings all but the bottom, which lies inside then."""
    ns = op.split(".")[0]
    insert = _out(f"{ns}.primitive", shape="box", size_mm=[10, 10, 10], feature="ins")
    insert = _out("model.transform", model=insert, translate_mm=[0, 0, 4])
    for name, pick in {"whole": "all", "skin": "faces(all)", "lump": "body(near=(0, 0, 4))"}.items():
        insert = _out("model.tag", model=insert, name=name, select=pick)
    volume = {"op": "measure.volume", "with": {}, "assert": ["volume_mm3 <= 1001"]}
    asks: list[tuple[str, str, list[str], dict[str, Any]]] = [
        ("mass", "max_mass", ["all"], {"max_g": 2}),
        ("size", "envelope", ["all"], {"max_size_mm": [11, 11, 11]}),
        ("walls", "min_wall", ["faces(all)"], {"min_mm": 9}),
        ("volume", "assert", [], volume),
        ("thick", "assert", [], {"op": "measure.thickness", "with": {"region": "all"}, "assert": ["min_mm >= 9"]}),
        ("floor", "no_seam", ["ins.bottom"], {}),
    ]
    for name, kind, targets, params in asks:
        insert = _out("model.intent", model=insert, kind=kind, targets=targets, params=params, id=name)
    housing = _out("model.tag", model=_box(ns, [60, 40, 12]), name="body", select="all")
    with in_process():
        env = execute(op, {"a": housing, "b": insert, "op": "cut"})
        both = execute(op, {"a": housing, "b": insert, "op": "union"}).model()
    assert dict(env.model().tags) == {"body": "all"} and [i.id for i in env.model().intents] == ["floor"]
    (floor,) = _faces(env.model(), "ins.bottom")
    assert floor.centroid_mm[2] == pytest.approx(-1) and "lost" not in env.summary
    gone = (("mass", "all"), ("size", "all"), ("walls", "faces(all)"), ("volume", "all"), ("thick", "all"))
    assert [w["msg"] for w in env.warn] == [
        f"{op}: tags lump of b, skin of b, whole of b no longer resolve",
        f"{op}: " + "; ".join(f"intent {name} of b removed (target {target} gone)" for name, target in gone),
    ]
    assert {w["resolved"] for w in env.warn} == {"they are about all of a tool, which is no part of the result"}
    assert set(both.tags) == {"body", "whole", "skin", "lump"}
    assert [i.id for i in both.intents] == [name for name, _ in gone]


@pytest.mark.parametrize("op", BOOLEANS)
def test_what_the_second_part_of_a_union_loses_is_lost(op: str) -> None:
    """Two blocks side by side, each with a tag `lid` on its top and a load on it: 20 N and 30 N, both called load_1. When an
    exact union makes one face of the two flush tops, the 30 N cannot be said of a part of it: that is a loss, although the
    result has a load_1, and a strength check would go on with 20 N. The same in an intersection that cuts the second top
    away. A mesh keeps the two tops apart, and so do all three when the second block is 1 mm lower: both loads are there."""
    ns = op.split(".")[0]

    def block(size: list[float], at: tuple[float, float, float], force: float) -> Any:
        made = _out("model.tag", model=_box(ns, size, at), name="lid", select="primitive1.top")
        return _out("model.intent", model=made, kind="load", targets=["lid"], params={"force_n": [0, 0, force]})

    first = block([40, 20, 6], (0, 0, 0), -20)
    for how, size, at, why in (
        ("union", [40, 20, 6], (40, 0, 0), "merged with another face" if ns == "part" else ""),
        ("union", [40, 20, 5], (40, 0, -0.5), ""),
        ("intersect", [40, 20, 8], (10, 0, 1), "gone"),
    ):
        with in_process():
            env = execute(op, {"a": first, "b": block(size, at, -30), "op": how})
        lost = [w["msg"] for w in env.warn if "LOST" in w["code"] and not w.get("resolved")]
        loads = {i.id: (i.params["force_n"][2], _faces(env.model(), i.targets[0])) for i in env.model().intents}
        assert loads["load_1"][0] == -20
        if why:
            assert env.summary.endswith("(tag lost, intent lost)") and list(loads) == ["load_1"]
            assert lost == [
                f"{op}: tag lid of b {'no longer resolves' if why == 'gone' else 'lost: ' + why}",
                f"{op}: intent load_1 of b removed (target lid {why})",
            ]
            continue
        assert not lost and loads["load_1_2"][0] == -30
        assert [f.centroid_mm[0] for _, (f,) in loads.values()] == pytest.approx([0, 40], abs=1e-6)


def test_a_part_that_is_only_looked_at_keeps_its_records(ws: Any) -> None:
    """A bead is swept onto a plate along the edge of another block. The block has tags and requirements, also one on all of
    it. None of them goes on the plate, whose faces have the same names, and none is lost: the block still has them."""
    block = _out("model.tag", model=_box("part", [30, 10, 4]), name="grip", select="primitive1.side[+x]")
    block = _out("model.tag", model=block, name="whole", select="all")
    block = _out("model.intent", model=block, kind="no_seam", targets=["grip"], id="clean")
    plate = _out("model.tag", model=_box("part", [60, 60, 6], (0, 0, 5)), name="lid", select="primitive1.top")
    bead = _out("model.transform", model=_out("sketch.circle", r_mm=1, plane="yz"), translate_mm=[-15, 5, 2])
    with in_process():
        execute("model.transform", {"model": block, "save_as": "block"})
        path = "block::primitive1.side[+y]^primitive1.top"
        env = execute("part.sweep", {"profile": bead, "path": path, "model": plate, "op": "union"})
    assert env.ok and "lost" not in env.summary
    assert list(env.model().tags) == ["lid"] and not env.model().intents
    assert [w["msg"] for w in env.warn] == [
        "part.sweep: tags grip of path, whole of path no longer resolve",
        "part.sweep: intent clean of path removed (target grip gone)",
    ]
    assert {w["resolved"] for w in env.warn} == {"the result has none of its faces, it keeps them"}


def test_a_sketch_does_not_take_the_names_of_the_tags() -> None:
    """A boss is extruded from a sketch onto a part. Both have a tag `lid`. A line of a sketch is no face, so its tag does
    not go on the part, whose own one keeps its name. The drawing of a part keeps its own tag in the same way when it is
    given dimensions for a part with a tag of that name."""
    part = _out("model.tag", model=_box("part", [40, 20, 10]), name="lid", select="faces(normal=+z)")
    sketch = _out("model.tag", model=_square_at(0), name="lid", select="e1")
    with in_process():
        env = execute("part.extrude", {"profile": sketch, "model": part, "distance_mm": 12, "op": "union"})
    assert list(env.model().tags) == ["lid"]
    (top,) = _faces(env.model(), "lid")
    assert top.area_mm2 == pytest.approx(800 - 64, rel=1e-6)
    assert "lost" not in env.summary
    assert [(w["msg"], w["resolved"].split(",")[0]) for w in env.warn] == [
        ("part.extrude: tag lid of profile no longer resolves", "the sketch keeps them")
    ]
    views = _out("model.tag", model=_out("draw.views", model=part), name="lid", select="VISIBLE_top/e0")
    assert _out("draw.auto_dims", target=views, model=part).tags["lid"] == "VISIBLE_top/e0"


@pytest.mark.parametrize("op", BOOLEANS)
def test_equal_names_are_numbered_by_position(op: str) -> None:
    """Every boolean numbers faces of one name by their centres, x first, then y, then z, whatever the order of the
    operands: ~1 is the post with the smallest x, and y decides between posts at one x."""
    ns = op.split(".")[0]
    for centres in ([(20, 0), (-20, 0)], [(-20, 0), (20, 0)], [(0, 15), (0, -15)]):
        first, second = (_box(ns, [4, 4, 10], (x, y, 0)) for x, y in centres)
        model = _out(op, a=first, b=second, op="union")
        for k, (x, y) in enumerate(sorted(centres), start=1):
            (top,) = _faces(model, f"primitive1.top~{k}")
            assert top.centroid_mm == pytest.approx((x, y, 5), abs=1e-6)


@pytest.mark.parametrize("ns", KERNELS)
def test_several_tools_are_numbered_by_position(ns: str) -> None:
    """Holes at x 20, 0 and -20 cut with one call, in this order: ~1 is at -20."""
    tools = [_pin(ns, 2, 20, (x, 0, 0)) for x in (20, 0, -20)]
    model = _out(f"{ns}.boolean", a=_box(ns, [60, 20, 5]), b=tools, op="cut")
    at = [_faces(model, f"primitive1.wall~{k}")[0].axis_point_mm[0] for k in (1, 2, 3)]
    assert at == pytest.approx([-20, 0, 20], abs=1e-6)


def test_a_move_keeps_the_names_of_a_part_from_a_script() -> None:
    """A part saved from a script has one name for all its faces, sav.face~1, ~2, ...: they are its only names, and a
    turn or a mirror keeps each on its face."""
    import build123d as bd

    from cad_for_ai.kernel.brep import BrepModel

    shape = bd.Box(60, 30, 10) - bd.Pos(24, -8, 0) * bd.Cylinder(2, 30) - bd.Pos(-20, 0, 5) * bd.Box(8, 40, 6)
    part = BrepModel.from_shape(shape, feature="sav")
    before = {f.name: (f.type, np.asarray(f.centroid_mm)) for f in _faces(part, "faces(all)")}
    assert len(before) >= 10 and all(str(n).startswith("sav.face~") for n in before)
    for name, move in TURNS.items():
        m4 = _turn(**move)
        for f in _faces(_out("model.transform", model=part, **move), "faces(all)"):
            kind, at = before[f.name]
            assert f.type == kind and f.centroid_mm == pytest.approx(m4[:3, :3] @ at + m4[:3, 3], abs=1e-6), (
                name,
                f.name,
            )


@pytest.mark.parametrize("ns", KERNELS)
def test_a_move_keeps_every_name_on_its_face_and_edge(ns: str) -> None:
    """An 80 x 30 x 8 plate with grooves at x -22 and 15: the top is left in pieces 13, 27 and 20 mm long. Whatever the
    move, each name (top~2; side[-y]^top~~1 where a mesh has one face for all pieces) stays on the piece it named: its
    centre goes where the matrix takes it. The next cut far away renames nothing either."""
    grooves = [_box(ns, [10, 40, 6], (x, 0, 4)) for x in (-22, 15)]
    plate = _out(f"{ns}.primitive", shape="box", size_mm=[80, 30, 8], feature="pl")
    plate = _out(f"{ns}.boolean", a=plate, b=grooves, op="cut")

    def places(model: Any) -> dict[str, np.ndarray]:
        faces = {f.name: np.asarray(f.centroid_mm) for f in _faces(model, "faces(all)")}
        return faces | {n: np.asarray(p).mean(axis=0) for n, p in model.edge_names().items()}

    before = places(plate)
    assert sum(("pl.top" in n and ("~2" in n or "~~2" in n)) for n in before) > 0
    for name, move in TURNS.items():
        moved, m4 = _out("model.transform", model=plate, **move), _turn(**move)
        after = places(moved)
        assert after.keys() == before.keys()
        for n, p in before.items():
            assert after[n] == pytest.approx(m4[:3, :3] @ p + m4[:3, 3], abs=1e-6), (name, n)
    turned = _out("model.transform", model=plate, rotate_deg=[0, 0, 180])
    cut = _out(f"{ns}.boolean", a=turned, b=_pin(ns, 1, 30, (30, 10, 0)), op="cut")
    faces = {f.name: f.centroid_mm for f in _faces(cut, "pl.top")}
    assert all(faces[n][0] == pytest.approx(after_x, abs=0.2) for n, after_x in ((n, -before[n][0]) for n in faces))


@pytest.mark.parametrize(
    ("op", "params"),
    [
        ("draw.views", {}),
        ("draw.section", {"plane": "plane:z=0"}),
        ("measure.section", {"plane": "plane:z=0"}),
        ("sketch.from_section", {"plane": "plane:z=0"}),
        ("flatten.surface", {"faces": "top"}),
        ("mold.split", {}),
    ],
)
def test_what_is_made_from_a_part_does_not_take_its_tags_away(tagged: dict[str, Any], op: str, params: Any) -> None:
    """A drawing, a section or a mould is no later version of the part: the part keeps its tags and requirements, so the
    summary does not end with (tag lost, intent lost). The warnings are marked as resolved and say it. The same with a
    tag on a body, which none of them has."""
    part = tagged["mesh" if op == "mold.split" else "part"]
    part = _out("model.tag", model=part, name="lump", select="body(near=(0, 0, 0))")
    with in_process():
        env = execute(op, {"model": part, **params})
    assert env.ok and "lost" not in env.summary
    about = [w for w in env.warn if w["code"] in ("W_TAG_LOST", "W_INTENT_LOST")]
    assert about and all("keep" in w["resolved"] for w in about)


@pytest.mark.parametrize("ns", KERNELS)
def test_a_tag_on_a_body_stays_on_that_body(ns: str) -> None:
    """Two loose blocks at x 0 and 40, a tag on the one with the larger x. A third block at x 80 does not take it, nor
    does a hole in the tagged block change it; when this block is cut away, the tag is lost."""
    pair = _out(f"{ns}.boolean", a=_box(ns, [10, 10, 10]), b=_box(ns, [10, 10, 10], (40, 0, 0)), op="union")
    pair = _out("model.tag", model=pair, name="lone", select="bodies(max=x)")

    def centre(model: Any) -> float:
        (body,) = select(model, "lone").ids
        return float(entity_at(model, "body", body)[0])

    pair = _out("model.intent", model=pair, kind="load", targets=["bodies(max=x)"], params={"force_n": [0, 0, -1]})
    with in_process():
        env = execute(f"{ns}.boolean", {"a": pair, "b": _box(ns, [10, 10, 10], (80, 0, 0)), "op": "union"})
    third = env.model()
    assert centre(third) == pytest.approx(40, abs=1e-6)
    (new,) = select(third, "bodies(max=x)").ids
    assert [w["msg"] for w in env.warn] == [
        f"{ns}.boolean: intent load_1 does not cover body {new}, a new body that matches bodies(max=x)"
    ]
    drilled = _out(f"{ns}.boolean", a=third, b=_pin(ns, 2, 30, (42, 0, 0)), op="cut")
    assert 39 < centre(drilled) < 40
    gone = _out(f"{ns}.boolean", a=drilled, b=_box(ns, [12, 12, 12], (40, 0, 0)), op="cut")
    assert not gone.tags


@pytest.mark.parametrize("op", ["part.split", "mesh.split", "print.split_for_bed"])
def test_a_distance_between_two_halves_is_lost(op: str) -> None:
    """Two bores d 8, 300 mm apart, with a requirement on their distance and one on the clearance between them. The bar is
    cut between them: no half can be checked any more, so both requirements are gone from both, and the reply says it. A
    distance with one hole left would be read as the diameter of that hole. A cut beside both bores changes nothing."""
    ns = "part" if op == "part.split" else "mesh"
    pins = [
        _out(f"{ns}.primitive", shape="cylinder", r_mm=4, h_mm=60, feature=name, **KERNELS[ns])
        for name in ("left", "right")
    ]
    pins = [_out("model.transform", model=p, translate_mm=[x, 0, 0]) for p, x in zip(pins, (-150, 150))]
    bar = _out(f"{ns}.boolean", a=_box(ns, [400, 30, 20]), b=pins, op="cut")
    holes = ["left.wall", "right.wall"]
    size = {"nominal_mm": 292, "plus_mm": 0.2, "minus_mm": 0.2}
    bar = _out("model.intent", model=bar, kind="dimension", targets=holes, params=size, id="spacing")
    bar = _out("model.intent", model=bar, kind="clearance", targets=holes, params={"min_gap_mm": 100}, id="room")
    bar = _out("model.intent", model=bar, kind="no_seam", targets=holes, id="smooth", save_as="bar")

    def cut(x: float) -> tuple[Any, list[str]]:
        with in_process():
            env = execute(op, {"model": bar} | ({"plane": f"plane:x={x}"} if op != "print.split_for_bed" else {}))
        return env, [w["msg"] for w in env.warn if w["code"] == "W_INTENT_LOST" and not w.get("resolved")]

    env, lost = cut(0)
    apart = "removed (targets left.wall, right.wall on different models)"
    assert env.summary.endswith("(intent lost)")
    assert lost == [f"{op}: intent spacing {apart}; intent room {apart}"]
    for role in env.models:
        (rest,) = env.model(role).intents
        assert rest.id == "smooth" and len(rest.targets) == 1
    if op != "print.split_for_bed":  # which chooses the place of the cut itself
        env, lost = cut(170)
        assert not lost and [i.id for i in env.model("below").intents] == ["spacing", "room", "smooth"]


@pytest.mark.parametrize("ns", KERNELS)
def test_all_faces_stay_all_faces(ns: str) -> None:
    """`faces(all)` names no faces but all there are, like `all`: a requirement on it has to cover the wall of a hole that
    is drilled later, and nothing of it is lost when the part is cut in two."""
    part = _out("model.tag", model=_box(ns, [40, 20, 10]), name="skin", select="faces(all)")
    part = _out("model.intent", model=part, kind="no_seam", targets=["faces(all)", "edges()"], id="clean")
    with in_process():
        env = execute(f"{ns}.boolean", {"a": part, "b": _pin(ns, 3, 30, (10, 0, 0)), "op": "cut"})
        halves = execute(f"{ns}.split", {"model": env.model(), "plane": "plane:x=0"})
    assert not env.warn and not halves.warn
    for model in (env.model(), halves.model("above"), halves.model("below")):
        assert model.tags["skin"] == "faces(all)" and model.intents[0].targets == ("faces(all)", "edges()")


@pytest.mark.parametrize("ns", KERNELS)
def test_a_tag_on_many_faces_stays_short(ns: str, ws: Any) -> None:
    """36 pockets, a tag and a requirement on their floors (all faces that look up but the top). After one more pocket the
    stored tag is the rule without the new floor, not a list of 36 names; the requirement takes the new one in. Turned
    over no rule says it any more: the list is stored, but model.info and a warning quote the first names and the number."""
    pockets = [_box(ns, [4, 4, 6], (10 * i - 25, 10 * j - 25, 4)) for i in range(6) for j in range(6)]
    plate = _out(f"{ns}.boolean", a=_box(ns, [70, 70, 8]), b=pockets, op="cut")
    floors = "faces(normal=+z, z<2)"
    plate = _out("model.tag", model=plate, name="floors", select=floors)
    plate = _out("model.intent", model=plate, kind="no_seam", targets=[floors], id="clean")
    more = _out(f"{ns}.primitive", shape="box", size_mm=[4, 4, 6], feature="extra")
    more = _out("model.transform", model=more, translate_mm=[33, 33, 4])
    cut = _out(f"{ns}.boolean", a=plate, b=more, op="cut")
    assert cut.tags["floors"] == f"{floors}-extra.bottom" and cut.intents[0].targets == (floors,)
    assert len(select(cut, "floors").ids) == 36
    with in_process():
        over = execute("model.transform", {"model": cut, "rotate_deg": [180, 0, 0], "save_as": "over"}).model()
        assert len(over.tags["floors"]) > 700 and len(select(over, "floors").ids) == 36
        info = execute("model.info", {"model": "over"})
        shown = info.data["tags"]["floors"]
        assert len(shown) < 130 and shown.endswith("+... (36 in all)")
        assert info.data["intents"]["rows"][0][2].endswith("+... (37 in all)")
        half = {"a": "over", "b": _box(ns, [40, 80, 20], (20, 0, 0)), "op": "cut"}
        (tag, intent) = (w["msg"] for w in execute(f"{ns}.boolean", half).warn)
    assert "tag floors lost 18 of its 36 faces" in tag
    assert "intent clean lost 19 of its 37 faces" in intent and len(intent) < 220
