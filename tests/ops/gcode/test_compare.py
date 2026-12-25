"""gcode.compare acceptance: identical files, the seam-jump pair, dropped solid fill (negative control and
repair), lost walls and infill, face names of moved seams, lost layers, and parts or settings that changed."""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

import manifold3d as m3d
import numpy as np
import pytest
import shapely

from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.gcode import synth
from cad_for_ai.lib.gcode.beads import inset, section_at, to_shapely
from cad_for_ai.ops.gcode import compare as _compare  # noqa: F401 - registers gcode.compare
from cad_for_ai.ops.gcode import read as _read  # noqa: F401 - registers gcode.read and the toolpath fixtures
from cad_for_ai.testing import call, envelope, fixture_model

A = synth.bead_area(0.45, 0.2)
S = synth.spacing(0.45, 0.2)
COMB = Path(__file__).resolve().parents[2] / "data" / "slicers" / "orca242_comb.gcode"


def _travel_m(tp: object) -> float:
    c = tp.cols  # type: ignore[attr-defined]
    t = c["kind"] == 0
    return float(
        np.sqrt(
            (c["x1_mm"][t] - c["x0_mm"][t]) ** 2
            + (c["y1_mm"][t] - c["y0_mm"][t]) ** 2
            + (c["z1_mm"][t] - c["z0_mm"][t]) ** 2
        ).sum()
        / 1000.0
    )


def test_identical_files_have_all_deltas_zero() -> None:
    """A toolpath against itself: every delta 0, every layer compared and unchanged, every check passes."""
    res = call("gcode.compare", a="fixture:gcode_box", b="fixture:gcode_box")
    for key in ("time_delta_pct", "travel_delta_m", "filament_delta_g", "retractions_delta", "seams_moved"):
        assert res.data[key] == 0
    assert res.data["layers_compared"] == 10 and res.data["solid_fill_short_layers"] == 0
    assert all(row[1] == 0 for row in res.data["features"]["rows"])
    assert res.verdict == "pass" and not res.findings


def test_seam_jump_pair_fails_the_default_comparison() -> None:
    """R-gcode-0001's mechanism: the pillars grown 0.2 mm in x, their seams jumped to the outer sides and the order
    to a zigzag: travel grows by the two diagonals minus two sides per layer (travel b - travel a measured on the
    toolpaths, over 5 m), every seam moved (4 x 150), and the default comparison fails on travel."""
    a, _ = fixture_model("gcode_pillars", variant="a")
    b, _ = fixture_model("gcode_pillars", variant="b")
    res = call("gcode.compare", a=a, b=b)
    assert res.data["travel_delta_m"] == pytest.approx(_travel_m(b) - _travel_m(a), rel=1e-9)
    assert res.data["travel_delta_m"] > 5.0 and res.data["seams_moved"] == 600
    status = {c.id: c.status for c in res.checks}
    assert status["gcode.travel_delta_m"] == "fail" and res.verdict == "fail"
    assert res.data["time_delta_pct"] > 3.0 and status["gcode.time_delta_pct"] == "fail"  # the detours cost time
    assert any(f.code == "GCODE_SEAM_MOVED" and f.count == 600 for f in res.findings)


def test_dropped_solid_fill_is_short_and_counted() -> None:
    """Negative control: two unchanged layers of b lose four serpentine lines each (the narrow_solid_dropout
    quirk): those layers are short by 4 x (20 - 2 (w/2 + 2 s)) A mm3, solid_fill_short_layers = 2 fails the check
    with GCODE_SOLID_FILL_SHORT (one place, count 2); the repaired b (identical to a) passes."""
    text = synth.box_print(20, 20, 2)
    lines = text.splitlines()
    starts = [i for i, ln in enumerate(lines) if ln == ";LAYER_CHANGE"] + [len(lines)]
    for k in (3, 7):
        first = next(i for i in range(starts[k], starts[k + 1]) if lines[i] == ";TYPE:solid_infill")
        hit = [i for i in range(first, starts[k + 1]) if lines[i].startswith("G1 X") and " E" in lines[i]][6:14:2]
        for i in hit:
            lines[i] = lines[i].split(" E")[0] + " F9000"
    plate = synth.plate((110, 110)).tolist()
    a = call("gcode.read", content=text, plate_transform=plate).models["out"]
    b = call("gcode.read", content="\n".join(lines) + "\n", plate_transform=plate).models["out"]
    res = call("gcode.compare", a=a, b=b)
    assert res.data["solid_fill_short_layers"] == 2
    short = [f for f in res.findings if f.code == "GCODE_SOLID_FILL_SHORT"]
    lost = 4 * (20 - 2 * (0.45 / 2 + 2 * S)) * A
    assert sum(f.count for f in short) == 2  # the runtime clusters the two (2 mm apart in z) into one place
    assert all(f.value == pytest.approx(-lost, rel=1e-4) for f in short)
    assert next(c for c in res.checks if c.id == "gcode.solid_fill_short_layers").status == "fail"
    again = call("gcode.compare", a=a, b=a)
    assert again.data["solid_fill_short_layers"] == 0 and again.verdict == "pass"


def test_model_names_the_faces_of_moved_seams() -> None:
    """Seams moved from side +x to side -x of the box (one per layer, 10 layers): with the model they are named
    box.side[-x] (registered into the model frame); without it they carry no ref."""
    res = call(
        "gcode.compare",
        a="fixture:gcode_box:seam=+x",
        b="fixture:gcode_box:seam=-x",
        model="fixture:box:x_mm=20,y_mm=20,z_mm=2",
    )
    assert res.data["seams_moved"] == 10
    moved = [f for f in res.findings if f.code == "GCODE_SEAM_MOVED"]
    assert sum(f.count for f in moved) == 10 and {f.ref for f in moved} <= {"box.side[-x]", "box.bottom", "box.top"}
    assert any(f.ref == "box.side[-x]" for f in moved)
    bare = call("gcode.compare", a="fixture:gcode_box:seam=+x", b="fixture:gcode_box:seam=-x")
    assert all(f.ref is None for f in bare.findings if f.code == "GCODE_SEAM_MOVED")


def _drop_solid(text: str, layer: int, lines_out: int = 8) -> str:
    """The G-code with `lines_out` serpentine lines of layer `layer`'s solid infill left without E."""
    lines = text.splitlines()
    starts = [i for i, ln in enumerate(lines) if ln == ";LAYER_CHANGE"] + [len(lines)]
    first = next(i for i in range(starts[layer], starts[layer + 1]) if lines[i] == ";TYPE:solid_infill")
    hit = [i for i in range(first, starts[layer + 1]) if lines[i].startswith("G1 X") and " E" in lines[i]]
    for i in hit[10 : 10 + 2 * lines_out : 2]:
        lines[i] = lines[i].split(" E")[0] + " F9000"
    return "\n".join(lines) + "\n"


def test_moved_print_compares_in_the_model_frame(ws: object) -> None:
    """G-R1: each toolpath goes back to the model frame by its own recorded plate transform. The same box placed
    2 mm further in x (its transform says so) is the same print: every layer unchanged, no seam moved, no change.
    Re-centred by 0.1 mm (as slice.run centres a footprint that grew elsewhere) with 8 solid-infill lines dropped
    on layer 6, the layer is still compared and short: solid_fill_short_layers 1 fails. Without recorded
    transforms the comparison stays on the plate, where the moved box shows 10 moved seams: W_GCODE_PLATE_FRAME
    warns, and with no layer unchanged the solid-fill check is unverifiable (warn, value null)."""
    a = synth.toolpath_of(synth.box_print(20, 20, 2), synth.plate((110, 110)))
    moved = synth.toolpath_of(synth.box_print(20, 20, 2, at_mm=(112, 110)), synth.plate((112, 110)))
    res = call("gcode.compare", a=a, b=moved)
    assert res.data["seams_moved"] == 0 and res.data["solid_fill_short_layers"] == 0
    assert res.data["layers_compared"] == 10 and res.verdict == "pass" and res.summary == "no change"
    text = _drop_solid(synth.box_print(20, 20, 2, at_mm=(110.1, 110)), 5)
    short = call("gcode.compare", a=a, b=synth.toolpath_of(text, synth.plate((110.1, 110))))
    assert short.data["solid_fill_short_layers"] == 1 and short.data["seams_moved"] == 0
    assert next(c for c in short.checks if c.id == "gcode.solid_fill_short_layers").status == "fail"
    plain_a = synth.toolpath_of(synth.box_print(20, 20, 2))
    plain_b = synth.toolpath_of(synth.box_print(20, 20, 2, at_mm=(112, 110)))
    env = envelope("gcode.compare", a=plain_a, b=plain_b)
    assert env["data"]["seams_moved"] == 10 and "W_GCODE_PLATE_FRAME" in {w["code"] for w in env["warn"]}
    rows = {row[0]: row for row in env["checks"]["rows"]}
    assert rows["gcode.solid_fill_short_layers"][1:3] == ["warn", None] and env["verdict"] == "warn"


def test_a_finding_names_the_layer_that_lost_most() -> None:
    """Layer 5 (z 1.2) of b lacks six infill lines, the next one lacks one line. The two are one finding: at z 1.2,
    with the volume of the six lines. Its size is the volume of all seven."""
    plate = synth.plate((110, 110))
    text = synth.box_print(20, 20, 2)
    b = synth.toolpath_of(_drop_solid(_drop_solid(text, 5, 6), 6, 1), plate)
    res = call("gcode.compare", a=synth.toolpath_of(text, plate), b=b)
    (short,) = (f for f in res.findings if f.code == "GCODE_SOLID_FILL_SHORT")
    line = (20 - 2 * (0.45 / 2 + 2 * S)) * A
    assert short.count == 2 and short.at[2] == pytest.approx(1.2)
    assert short.value == pytest.approx(-6 * line, rel=1e-4) and short.size == pytest.approx(7 * line, rel=1e-4)


def _box(
    z_mm: float,
    h: float = 0.2,
    *,
    shell: int = 4,
    infill: float = 1.0,
    at: tuple[float, float] = (110, 110),
    x_mm: float = 24.0,
    y_mm: float = 16.0,
    layers: Sequence[float] = (),
) -> str:
    """A perfect slice of a box of x_mm x y_mm (24 x 16): `shell` solid layers at the bottom and at the top, 15 % infill
    between. infill: share of their plastic that the solid lines carry. layers: the height of each layer."""
    g = synth.GcodeWriter(settings={"top_shell_layers": shell, "bottom_shell_layers": shell})
    heights = list(layers) or [h] * round(z_mm / h)
    n = len(heights)
    for k, high in enumerate(heights):
        s = synth.spacing(0.45, high)
        d = 0.45 / 2 + 2 * s
        g.layer(round(sum(heights[: k + 1]), 6), high)
        solid = k < shell or k >= n - shell
        synth._walls_and_fill(g, *at, x_mm, y_mm, 0.45, high, 2, "none" if solid else "sparse", "x", "+x")
        if solid:
            box = (at[0] - x_mm / 2 + d, at[1] - y_mm / 2 + d, at[0] + x_mm / 2 - d, at[1] + y_mm / 2 - d)
            g.path(synth.hatch_rect(*box, s, "x"), "solid_infill", 0.45, high, volume_scale=infill)
    return g.text()


def _tp(text: str, at: tuple[float, float] = (110, 110), z0: float = 0.0) -> object:
    """The toolpath of a model whose own origin was placed at `at`; its lowest point (z0 in its own frame) lies on
    the bed."""
    plate = synth.plate(at)
    plate[2, 3] = -z0
    return synth.toolpath_of(text, plate)


def _empty(text: str, layer: int, names: tuple[str, ...] = ()) -> str:
    """The G-code with layer `layer` (from 0) without plastic, or without that of the named features only."""
    out, k, feature = [], -1, ""
    for line in text.splitlines():
        k += line.startswith(";LAYER_CHANGE")
        feature = line[6:] if line.startswith(";TYPE:") else feature
        if k == layer and (not names or feature in names):
            line = re.sub(r"(G1 X.*) E[\d.]+", r"\1", line)
        out.append(line)
    return "\n".join(out) + "\n"


def _cut(text: str, layers: int) -> str:
    """The first `layers` layers of a G-code."""
    return ";LAYER_CHANGE".join(text.split(";LAYER_CHANGE")[: layers + 1])


def _hold(text: str, layers: Sequence[int], names: tuple[str, ...], share: float) -> str:
    """The G-code whose layers (from 0) hold so much of the plastic of the named features."""
    out, k, feature = [], -1, ""
    for line in text.splitlines():
        k += line.startswith(";LAYER_CHANGE")
        feature = line[6:] if line.startswith(";TYPE:") else feature
        if k in layers and feature in names:
            line = re.sub(
                r"(G1 X.*) E([\d.]+)", lambda m: f"{m[1]} E{share * float(m[2]):.7f}" if share else m[1], line
            )
        out.append(line)
    return "\n".join(out) + "\n"


@pytest.mark.parametrize(
    ("feature", "what", "layers"),
    [
        ("inner_wall", "walls", (8, 9, 10)),
        ("sparse_infill", "infill", (8, 9, 10)),
        ("solid_infill", "solid infill", (2,)),
    ],
)
def test_lost_walls_and_infill_fail(feature: str, what: str, layers: tuple[int, ...]) -> None:
    """Layers of b that lost one kind of line, although they still print, fail with the kind, the place and the volume. The
    time and the travel do not show it. So does infill that lacks a twentieth, because no outline of the part changed."""
    whole = _box(4.0)
    res = call("gcode.compare", a=_tp(whole), b=_tp(_hold(whole, layers, (feature,), 0.0)))
    status = {c.id: c.status for c in res.checks}
    assert res.data["solid_fill_short_layers"] == len(layers) and status["gcode.solid_fill_short_layers"] == "fail"
    assert status["gcode.travel_delta_m"] == "pass" and status["gcode.layers_missing"] == "pass"
    assert res.summary.startswith(f"{len(layers)} layer{'s' if len(layers) > 1 else ''} lost {what}")
    (short,) = (f for f in res.findings if f.code == "GCODE_SOLID_FILL_SHORT")
    assert short.sev == "fail" and short.hint == f"{what} missing on an unchanged layer: slice again and compare"
    assert short.z_mm == pytest.approx((0.2 * layers[0] + 0.2, 0.2 * layers[-1] + 0.2))
    lost = next(-row[1] for row in res.data["features"]["rows"] if row[0] == feature)
    assert lost > 0 and short.size == pytest.approx(lost, rel=1e-4)
    if feature == "inner_wall":
        d = 2 * (0.45 / 2 + S)
        assert lost == pytest.approx(3 * 2 * (24 - d + 16 - d) * A, rel=1e-4)
    if feature == "sparse_infill":
        for share, count in ((0.86, 3), (0.95, 3), (0.998, 0)):
            res = call("gcode.compare", a=_tp(whole), b=_tp(_hold(whole, layers, (feature,), share)))
            assert res.data["solid_fill_short_layers"] == count, share


def test_one_part_of_a_plate_lost_its_infill() -> None:
    """A post of 8 mm beside a block of 50 x 40 mm. Without all of its infill the layers lack 3 % of theirs, and that is a
    loss, because the outlines of both parts are the same."""
    block = _box(4.0, x_mm=50, y_mm=40, at=(90, 110)).split(";LAYER_CHANGE")
    post = _box(4.0, x_mm=8, y_mm=8, at=(130, 105))

    def plate(post: str) -> object:
        layers = zip(block[1:], post.split(";LAYER_CHANGE")[1:])
        return _tp(block[0] + "".join(f";LAYER_CHANGE{one}{other.split(chr(10), 4)[4]}" for one, other in layers))

    res = call("gcode.compare", a=plate(post), b=plate(_hold(post, range(20), ("sparse_infill",), 0.0)))
    lost = next(row for row in res.data["features"]["rows"] if row[0] == "sparse_infill")
    assert -5 < lost[2] < -2
    assert (
        res.data["solid_fill_short_layers"] == 12 and res.verdict == "fail" and "12 layers lost infill" in res.summary
    )


def test_infill_that_lies_elsewhere() -> None:
    """The pattern of the infill starts from the middle of the part. When a slab at the bottom makes the part 6 mm longer,
    a line of infill less on layer 10 and 1 % less solid lines on layer 18 are right, and so they are 30 mm beside the
    first print, where slicers round differently. Lost walls are a loss all the same, and so is all the infill of a
    layer. For a part of the same size at the same place each of these is one."""
    whole = _box(4.0)
    wide = ";LAYER_CHANGE".join([*_box(4.0, x_mm=30.0).split(";LAYER_CHANGE")[:3], *whole.split(";LAYER_CHANGE")[3:]])
    beside, judged = (80.0, 133.7), {}
    for name, text, at in (
        ("the same", whole, (110, 110)),
        ("a slab", wide, (110, 110)),
        ("moved", _box(4.0, at=beside), beside),
    ):
        shifted = _hold(_hold(text, (9,), ("sparse_infill",), 5 / 6), (17,), ("solid_infill",), 0.99)
        cases = [shifted, _empty(text, 9, ("inner_wall",)), _empty(text, 9, ("sparse_infill",))]
        found = [call("gcode.compare", a=_tp(whole), b=_tp(t, at), max_time_delta_pct=50) for t in cases]
        judged[name] = [r.data["solid_fill_short_layers"] for r in found]
        assert all(r.data["layers_judged"] == (13 if text is wide else 20) for r in found)
    assert judged == {"the same": [2, 1, 1], "a slab": [0, 1, 1], "moved": [0, 1, 1]}


def test_a_part_that_was_turned_on_the_plate() -> None:
    """Infill lies the same way on the plate, so in a part that was turned by 90 deg it lies the other way: 13 lines of 14
    mm instead of 6 of 22 mm. Nothing is lost."""
    turned = synth.plate((110, 110))
    turned[:2, :2] = [[0, -1], [1, 0]]
    a, b = _tp(_box(4.0)), synth.toolpath_of(_box(4.0, x_mm=16.0, y_mm=24.0), turned)
    for one, other in ((a, b), (b, a)):
        res = call("gcode.compare", a=one, b=other, max_time_delta_pct=50, max_travel_delta_m=50)
        assert res.data["layers_judged"] == 20 and res.data["solid_fill_short_layers"] == 0, res.summary


def _with_a_hole(x: float, settings: dict[str, object] | None = None) -> str:
    """A plate of 30 x 20 x 2 mm with a hole of 12 mm at x, two walls and four lines of infill, 8 mm apart."""
    plate = m3d.Manifold.cube((30, 20, 2)) - m3d.Manifold.cylinder(9, 6, 6, 48).translate((x, 10, -1))
    mesh = MeshModel.from_manifold(plate, feature="plate")
    inside, g = to_shapely(inset(section_at(mesh, 1.0), 0.9)), synth.GcodeWriter()
    for u in (3, 11, 19, 27):
        across = shapely.intersection(shapely.LineString([(u, 0), (u, 20)]), inside)
        for part in shapely.get_parts(across):
            g.path(list(part.coords), "sparse_infill", 0.45, 0.2)
    infill = g.text()[g.text().index(";TYPE:sparse_infill") :]
    head, *layers = synth.mesh_print(mesh, loops=2, settings=settings).split(";LAYER_CHANGE")
    return head + "".join(f";LAYER_CHANGE{layer}{infill}" for layer in layers)


def test_a_hole_that_moved_loses_no_infill() -> None:
    """A hole at another place leaves the length and the box of the outlines as they are, but takes 15 % more out of the
    lines of infill. That is no loss: the layers are changed ones, which is a warning. Beside a hole that stayed where it
    was the same 15 % are lost."""
    a, b = _with_a_hole(11), _with_a_hole(15)
    res = call("gcode.compare", a=_tp(a), b=_tp(b), max_time_delta_pct=50)
    less = next(row for row in res.data["features"]["rows"] if row[0] == "sparse_infill")
    assert less[2] == pytest.approx(-15, abs=2) and res.data["solid_fill_short_layers"] == 0
    assert res.data["layers_compared"] == 10 and res.data["layers_judged"] == 0 and res.verdict == "warn"
    assert "no unchanged layer: plastic not compared" in res.summary
    res = call("gcode.compare", a=_tp(a), b=_tp(_hold(a, range(10), ("sparse_infill",), 0.85)))
    assert res.data["solid_fill_short_layers"] == 10 and res.verdict == "fail"


def test_a_hole_that_moved_on_the_layers_above() -> None:
    """From layer 6 on the hole lies elsewhere. What a slicer lays on layer 5 depends on the layers above it, so a fifth
    less infill there is right. Layer 1 is too far away for that: a fifth is a loss there, but not a twentieth, because
    the infill of a part that changed may differ a little everywhere."""
    settings = {"top_shell_layers": 1, "bottom_shell_layers": 1}
    a, moved = (_with_a_hole(x, settings).split(";LAYER_CHANGE") for x in (11, 15))
    b, whole = ";LAYER_CHANGE".join([*a[:6], *moved[6:]]), ";LAYER_CHANGE".join(a)
    for layer, share, short in ((4, 0.8, 0), (0, 0.8, 1), (0, 0.95, 0)):
        less = _hold(b, (layer,), ("sparse_infill",), share)
        res = call("gcode.compare", a=_tp(whole), b=_tp(less), max_time_delta_pct=50)
        assert res.data["solid_fill_short_layers"] == short, (layer, share, res.summary)


def test_a_small_hole_that_was_closed() -> None:
    """One of 15 holes in a plate is gone, the smallest. All other lines are the same, and nothing is lost: the walls round
    it, 0.6 % of all walls, are not needed any more. The outline is 0.45 % shorter."""
    places = [(14 + 23 * (i % 5), 14 + 26 * (i // 5), -1) for i in range(14)]
    bores = [m3d.Manifold.cylinder(9, 5, 5, 48).translate(place) for place in places]
    plate = m3d.Manifold.cube((120, 80, 1)) - m3d.Manifold.batch_boolean(bores, m3d.OpType.Add)
    drilled = plate - m3d.Manifold.cylinder(9, 0.4, 0.4, 32).translate((106, 66, -1))
    a, b = (_tp(synth.mesh_print(MeshModel.from_manifold(s, feature="plate"), loops=2)) for s in (drilled, plate))
    res = call("gcode.compare", a=a, b=b)
    lost = next(row for row in res.data["features"]["rows"] if row[0] == "inner_wall")
    assert lost[2] < -0.5 and res.data["layers_compared"] == 5
    assert res.data["solid_fill_short_layers"] == 0 and res.verdict == "warn", res.summary


def _solid(g: synth.GcodeWriter, loop: np.ndarray, mm3: float) -> None:
    """One loop of solid lines that holds so much plastic."""
    length = float(np.hypot(*np.diff(loop, axis=0).T).sum())
    g.path(loop, "solid_infill", 0.45, 0.2, volume_scale=mm3 / (length * A))


def _frame(
    opening: tuple[float, float], seam: str = "+x", lost: Sequence[int] = (), at: tuple[float, float] = (110, 110)
) -> str:
    """A solid frame of 40 x 30 mm round an opening, 2 mm high. Its loops begin in the middle of a side and leave a gap of
    0.06 mm there, as slicers do at a seam. One loop of solid lines holds what the walls leave open, but for the layers in
    `lost`."""
    g, (hx, hy) = synth.GcodeWriter(settings={"wall_loops": 2}), (v / 2 for v in opening)
    for k in range(10):
        g.layer(round(0.2 * (k + 1), 6), 0.2)
        rest = 4 * (20 * 15 - hx * hy) * 0.2
        for i, name in enumerate(("outer_wall", "inner_wall")):
            d = 0.225 + i * S
            for half in ((20 - d, 15 - d), (hx + d, hy + d)):
                loop = synth.rect_loop(*at, *half, seam)
                along = 0.03 * np.sign(loop[1] - loop[0])
                loop[0], loop[-1] = loop[0] + along, loop[-1] - along
                g.path(loop, name, 0.45, 0.2)
                rest -= float(np.hypot(*np.diff(loop, axis=0).T).sum()) * A
        if k not in lost:
            _solid(g, synth.rect_loop(*at, (20 + hx) / 2, (15 + hy) / 2), rest)
    return g.text()


@pytest.mark.parametrize("wider", [0.02, 0.1])
def test_a_little_more_clearance_loses_nothing(wider: float) -> None:
    """The opening of a frame gets 0.02 or 0.1 mm wider, which takes 1 or 6 % off its solid lines but leaves the length and
    the box of the outlines as they were. Nothing is lost, whichever way round. The same frame with its seams on another
    side has the same outline, also where the gap of one loop lies under the middle of a line of the other: there two
    layers without solid lines are a loss."""
    a, b = _tp(_frame((35.2, 25.2))), _tp(_frame((35.2 + wider, 25.2 + wider)))
    for one, other in ((a, b), (b, a)):
        res = call("gcode.compare", a=one, b=other)
        assert res.data["solid_fill_short_layers"] == 0 and res.data["layers_missing"] == 0, res.summary
        assert res.data["layers_judged"] == (0 if one is a else 10) and res.verdict == ("warn" if one is a else "pass")
    res = call("gcode.compare", a=a, b=_tp(_frame((35.2, 25.2), "-y", lost=(4, 5))))
    assert res.data["solid_fill_short_layers"] == 2 and res.data["layers_judged"] == 10 and res.verdict == "fail"


def test_an_outline_that_was_rounded_elsewhere() -> None:
    """The same model at another place on the plate: slicers round there, so that a line can lie 0.05 mm beside the one of
    the first print. It is the same outline, and two layers without inner walls are a loss."""
    a, at = _tp(_frame((35.2, 25.2))), (80.0, 133.7)
    beside = _frame((35.1, 25.1), at=at)
    for lost in ((), (4, 5)):
        res = call("gcode.compare", a=a, b=_tp(_hold(beside, lost, ("inner_wall",), 0.0), at))
        assert res.data["solid_fill_short_layers"] == len(lost) and res.data["layers_judged"] == 10


def _ring(seam_deg: float, lost: Sequence[int] = ()) -> str:
    """A solid ring from 8 to 14 mm radius, 2 mm high, whose walls are printed as arcs (G3) that begin at seam_deg."""
    g, turn = synth.GcodeWriter(settings={"wall_loops": 1}), np.radians(seam_deg)
    for k in range(10):
        g.layer(round(0.2 * (k + 1), 6), 0.2)
        for r in (13.775, 8.225):
            x, y = r * np.cos(turn), r * np.sin(turn)
            g.travel(110 + x, 110 + y)
            g.feature("outer_wall", 0.45)
            g.arc_to(110 + x, 110 + y, -x, -y, clockwise=False, w_mm=0.45, h_mm=0.2, sweep_rad=2 * np.pi)
        if k not in lost:
            _solid(g, synth.ngon_loop(110, 110, 11, 60, 0.0), np.pi * (13.55**2 - 8.45**2) * 0.2)
    return g.text()


def test_arcs_are_the_same_outline_wherever_they_begin() -> None:
    """Arcs are read as chords, which lie up to 0.01 mm beside those of a loop with another seam. Two layers without solid
    lines are a loss all the same."""
    a = _tp(_ring(0))
    for seam in (87, 91, 118.4):
        res = call("gcode.compare", a=a, b=_tp(_ring(seam, lost=(4, 5))))
        assert res.data["solid_fill_short_layers"] == 2 and res.data["layers_judged"] == 10, (seam, res.summary)


def test_other_settings_leave_a_doubt() -> None:
    """With other settings of walls or infill less plastic may be what was asked for. The reply names them and warns, and
    so does a layer that lost its walls or its solid lines. The infill is not compared at all. A speed changes no plastic."""
    whole = _box(4.0)
    head = "; wall_loops = 2\n; sparse_infill_density = {}\n; outer_wall_speed = {}\n"
    a = _tp(head.format("25%", 60) + whole)
    less = _hold(whole, range(20), ("sparse_infill",), 0.6)
    res = call("gcode.compare", a=a, b=_tp(head.format("15%", 60) + less))
    assert res.data["settings_changed"] == ["sparse_infill_density"] and res.data["solid_fill_short_layers"] == 0
    assert res.verdict == "warn" and res.summary.startswith("sparse_infill_density changed") and not res.findings
    res = call("gcode.compare", a=a, b=_tp(head.format("15%", 60) + _empty(less, 2, ("solid_infill",))))
    (short,) = res.findings
    assert short.sev == "warn" and short.value < -20 and res.verdict == "warn"
    assert "1 layer with less plastic in solid infill, sparse_infill_density changed" in res.summary
    assert (
        short.hint == "less plastic in solid infill than in a: the changed settings (settings_changed) may explain it"
    )
    res = call("gcode.compare", a=a, b=_tp(head.format("15%", 60) + _hold(less, (8, 9, 10), ("inner_wall",), 0.0)))
    assert res.data["solid_fill_short_layers"] == 3 and res.verdict == "warn"
    assert "3 layers with less plastic in walls" in res.summary
    res = call("gcode.compare", a=a, b=_tp(head.format("25%", 90) + whole))
    assert res.data["settings_changed"] == [] and res.verdict == "pass"
    res = call("gcode.compare", a=a, b=_tp(head.format("25%", 90) + less))
    assert res.data["solid_fill_short_layers"] == 12 and res.verdict == "fail"
    # files of two slicers share hardly any setting: the first twelve are named, all are counted
    res = call("gcode.compare", a=a, b=_tp("".join(f"; wall_{k} = 2\n" for k in range(13)) + whole))
    assert len(res.data["settings_changed"]) == 12 and "wall_loops, sparse_infill_density and 13 more" in res.summary
    assert next(c.value for c in res.checks if c.id == "gcode.settings_changed") == 15


@pytest.mark.parametrize(
    ("name", "counts"),
    [
        ("min_feature_size", True),
        ("counterbore_hole_bridging", True),
        ("infill_combination_max_layer_height", True),
        ("seam_gap", True),
        ("seam_slope_type", True),
        ("seam_position", False),
        ("small_perimeter_threshold", False),
        ("max_bridge_length", False),
        ("dont_slow_down_outer_wall", False),
        ("max_layer_height", False),
        ("support_line_width", False),
    ],
)
def test_which_settings_change_the_plastic(name: str, counts: bool) -> None:
    """Settings of walls and infill are named, but not those that only choose a speed or belong to supports."""
    whole = _box(4.0)
    res = call("gcode.compare", a=_tp(f"; {name} = 1\n{whole}"), b=_tp(f"; {name} = 2\n{whole}"))
    assert res.data["settings_changed"] == [name] * counts and res.verdict == ("warn" if counts else "pass")


def test_files_that_name_no_settings() -> None:
    """Some slicers write no settings into the file, so nobody knows whether they changed. That is no reason to warn about
    equal files. Less infill fails, and the hint names both explanations."""
    whole = _with_a_hole(11)
    same = call("gcode.compare", a=_tp(whole), b=_tp(whole))
    assert same.data["settings_changed"] is None and same.verdict == "pass"
    assert "gcode.settings_changed" not in {c.id for c in same.checks}
    res = call("gcode.compare", a=_tp(whole), b=_tp(_hold(whole, range(10), ("sparse_infill",), 0.6)))
    (short,) = res.findings
    assert (
        res.verdict == "fail"
        and short.hint == "infill missing on an unchanged layer, or other settings: the files name none"
    )


@pytest.mark.parametrize("share", [1.0, 0.8])
def test_lines_that_took_the_place_of_others(share: float) -> None:
    """A zone with fewer walls and solid lines instead holds the same plastic or a little less, so nothing is lost."""
    whole = _box(4.0)
    parts = _hold(whole, range(6, 11), ("inner_wall",), share).split(";LAYER_CHANGE")
    zone = [p.replace(";TYPE:inner_wall", ";TYPE:solid_infill") if 6 < k < 12 else p for k, p in enumerate(parts)]
    res = call("gcode.compare", a=_tp(whole), b=_tp(";LAYER_CHANGE".join(zone)))
    assert res.data["layers_judged"] == 20 and res.data["solid_fill_short_layers"] == 0 and res.verdict == "pass"


LOST = [
    ("the upper half", lambda t: _cut(t, 10), 10, (2.0, 4.0), "10 of 20 layers missing"),
    ("the last layer", lambda t: _cut(t, 19), 1, (3.8, 4.0), "1 of 20 layers missing"),
    ("a layer in the middle", lambda t: _empty(t, 7), 1, (1.4, 1.6), "1 of 20 layers missing"),
    ("the first layer", lambda t: _empty(t, 0), 1, (0.0, 0.2), "1 of 20 layers missing"),
    ("the walls of a layer", lambda t: _empty(t, 7, ("outer_wall",)), 1, (1.4, 1.6), "1 layer without outer walls"),
]


@pytest.mark.parametrize(("damage", "layers", "z_mm", "text"), [c[1:] for c in LOST], ids=[c[0] for c in LOST])
def test_lost_layers_fail(damage: object, layers: int, z_mm: tuple[float, float], text: str) -> None:
    """A 20-layer slice against a copy of itself that lost layers: the check on missing layers fails and the finding
    names the height, although the copy takes less time, travel and plastic. The other way round the copy has nothing
    to compare the added layers with, which is a warning, not a pass."""
    whole = _box(4.0)
    a, b = _tp(whole), _tp(damage(whole))  # type: ignore[operator]
    env = envelope("gcode.compare", a=a, b=b)
    assert env["data"]["layers_missing"] == layers and env["data"]["layers_a"] == 20 and env["verdict"] == "fail"
    assert env["summary"].startswith(text)
    status = {row[0]: row[1] for row in env["checks"]["rows"]}
    assert status["gcode.layers_missing"] == "fail" and status["gcode.layers_judged"] == "warn"
    assert status["gcode.time_delta_pct"] == "pass" and status["gcode.solid_fill_short_layers"] == "pass"
    (lost,) = (f for f in env["findings"]["top"] if f["code"] == "GCODE_LAYER_MISSING")
    assert lost["z_mm"] == pytest.approx(z_mm) and lost["size"] == layers and lost["sev"] == "fail"
    assert lost["at"] == pytest.approx([0.0, 0.0, sum(z_mm) / 2], abs=1e-6)
    back = call("gcode.compare", a=b, b=a, max_time_delta_pct=300)
    assert back.data["layers_missing"] == 0 and back.verdict == "warn"
    assert back.data["layers_added"] == (0 if "walls" in text else layers)
    assert back.data["layers_judged"] < back.data["layers_b"] == 20


@pytest.mark.parametrize(
    ("layers", "lost", "z_mm"),
    [
        ([0.2] + [0.28] * 19, 0, (0.0, 0.2)),
        ([0.2] + [0.3] * 12, 0, (0.0, 0.2)),
        ([0.25] + [0.3] * 12, 0, (0.0, 0.25)),
        ([0.3] * 12 + [0.2, 0.2, 0.12], 14, (4.0, 4.12)),
        ([0.3] * 6 + [0.12] + [0.3] * 6, 6, (1.8, 1.92)),
    ],
)
def test_a_lost_layer_may_be_the_thinnest(layers: list[float], lost: int, z_mm: tuple[float, float]) -> None:
    """The first layer is often thinner than the others, and with adaptive layers the last one or one between them. The
    rest of the two files lies at the same heights, so such a layer is missing, however thin it is."""
    whole = _box(0, layers=layers)
    box = f"fixture:box:x_mm=24,y_mm=16,z_mm={sum(layers):g}"
    for model in (None, box):
        res = call("gcode.compare", a=_tp(whole), b=_tp(_empty(whole, lost)), model=model)
        assert res.data["layers_missing"] == 1 and res.verdict == "fail", res.summary
        assert res.data["layers_a"] == len(layers) == res.data["layers_b"] + 1
        assert next(f for f in res.findings if f.code == "GCODE_LAYER_MISSING").z_mm == pytest.approx(z_mm)


@pytest.mark.parametrize("model", [None, "fixture:box:x_mm=25,y_mm=16,z_mm=10"])
def test_every_outline_changed_and_the_origin_moved(model: str | None) -> None:
    """Version 2 is 1 mm wider and has its origin in the middle instead of at the bottom. Both slices have 50 layers at
    the same heights above the bed, so none is missing or added; there is no unchanged layer to judge."""
    a, b = _tp(_box(10.0)), _tp(_box(10.0, x_mm=25.0), z0=-5.0)
    if model:
        model = call("model.transform", model=model, translate_mm=[0, 0, -5]).models["out"]
    res = call("gcode.compare", a=a, b=b, model=model, max_time_delta_pct=20)
    assert [res.data[k] for k in ("layers_compared", "layers_missing", "layers_added", "layers_judged")] == [
        50,
        0,
        0,
        0,
    ]
    assert res.verdict == "warn" and "missing" not in res.summary and "added" not in res.summary


def test_another_z_offset_or_a_raft_changes_no_layer() -> None:
    """The same print on a printer whose z offset moves every height by up to more than a layer, and on a raft: every
    layer lies at its height above the bed or the raft."""
    whole = _box(4.0)
    head = "; raft_layers = 0\n; z_offset = 0\n"
    a = _tp(head + whole)
    for offset in (0.15, 0.3, -0.15, -0.3):
        moved = re.sub(r"(;Z:|G1 Z)([\d.]+)", lambda m, dz=offset: f"{m[1]}{float(m[2]) + dz:g}", whole)
        res = call("gcode.compare", a=a, b=_tp(head.replace("z_offset = 0", f"z_offset = {offset}") + moved))
        assert res.verdict == "pass" and "layer" not in res.summary and res.data["layers_judged"] == 20, offset
    raised = re.sub(r"(;Z:|G1 Z)([\d.]+)", lambda m: f"{m[1]}{float(m[2]) + 1:g}", whole)
    first, rest = raised.split(";LAYER_CHANGE", 1)
    raft = synth.GcodeWriter()
    raft.layer(0.8, 0.8)
    raft.path(synth.hatch_rect(96, 100, 124, 120, 1.2), "RAFT", 1.2, 0.8)
    under = raft.text().split(";LAYER_CHANGE", 1)[1]
    b = _tp(f"{first};LAYER_CHANGE{under};LAYER_CHANGE{rest}")
    res = call("gcode.compare", a=_tp(whole), b=b, max_time_delta_pct=300)
    assert [res.data[k] for k in ("layers_compared", "layers_missing", "layers_added", "layers_judged")] == [
        20,
        0,
        0,
        20,
    ]


def test_a_part_made_lower_misses_nothing() -> None:
    """The box goes from 4 to 3 mm. Without a model nobody knows whether the file ends too early: fail, and the
    finding asks for the model. With the model of b (3 mm) nothing is missing, but the old top says nothing about the
    new one: warn. With a model of 4 mm the same file is truncated: fail."""
    a, b = _tp(_box(4.0)), _tp(_box(3.0))
    res = call("gcode.compare", a=a, b=b)
    assert res.data["layers_missing"] == 5 and res.verdict == "fail" and "model=" in res.findings[0].hint
    box = "fixture:box:x_mm=24,y_mm=16,z_mm="
    res = call("gcode.compare", a=a, b=b, model=box + "3")
    assert res.data["layers_missing"] == 0 and res.data["solid_fill_short_layers"] == 0 and not res.findings
    assert [res.data[k] for k in ("layers_a", "layers_b", "layers_compared", "layers_judged")] == [20, 15, 15, 10]
    assert res.verdict == "warn" and "plastic compared on 10 of 15 layers" in res.summary
    res = call("gcode.compare", a=a, b=b, model=box + "4")
    assert res.data["layers_missing"] == 5 and res.verdict == "fail" and "model=" not in res.findings[0].hint


@pytest.mark.parametrize("centred", [False, True], ids=["grows upwards", "grows both ways about its centre"])
def test_a_taller_part_lost_no_infill(centred: bool) -> None:
    """The box grows from 10 to 12 mm. Both slices have 4 solid layers at each end, so the old top layers get normal
    infill now. That is no loss: the slicer fills them by the layers above. 10 layers are new, and the top 4 of a and
    the one below (it carries the lowest solid one) are not judged. A real loss lower down is still found."""
    a = _tp(_box(10.0), z0=-5.0 if centred else 0.0)
    text = _box(12.0)
    res = call("gcode.compare", a=a, b=_tp(text, z0=-6.0 if centred else 0.0), max_time_delta_pct=50)
    assert [res.data[k] for k in ("layers_compared", "layers_added", "layers_judged", "layers_missing")] == [
        50,
        10,
        45,
        0,
    ]
    assert res.data["solid_fill_short_layers"] == 0 and res.verdict == "warn"
    assert "lost" not in res.summary and res.summary.startswith("10 layers added")
    res = call("gcode.compare", a=a, b=_tp(_drop_solid(text, 1, 2), z0=-6.0 if centred else 0.0))
    assert res.data["solid_fill_short_layers"] == 1
    (short,) = (f for f in res.findings if f.code == "GCODE_SOLID_FILL_SHORT")
    assert short.at[2] == pytest.approx(0.4 - (6.0 if centred else 0.0))
    assert short.value == pytest.approx(-2 * (24 - 2 * (0.45 / 2 + 2 * S)) * A, rel=1e-3)


@pytest.mark.parametrize(("ha", "hb"), [(0.24, 0.2), (0.2, 0.24), (0.2, 0.16), (0.16, 0.2), (0.3, 0.1)])
def test_other_layer_height_is_compared_per_mm(ha: float, hb: float) -> None:
    """A solid 4.8 mm box sliced twice, perfectly, at two layer heights: a thinner layer needs less plastic, so no
    layer is short, whichever way round. When the solid lines of b carry 14 % less plastic, every layer is short, also
    with thicker layers. With 15 % infill inside, the solid layers at the ends lie at other heights in the two slices:
    only the middle is judged, and nothing is short there."""
    a = _tp(_box(4.8, ha, shell=99))
    layers = round(4.8 / hb)
    res = call("gcode.compare", a=a, b=_tp(_box(4.8, hb, shell=99)), max_time_delta_pct=300, max_travel_delta_m=99)
    assert res.data["solid_fill_short_layers"] == res.data["layers_missing"] == res.data["layers_added"] == 0
    assert res.data["layers_judged"] == res.data["layers_compared"] == res.data["layers_b"] == layers
    assert res.verdict == "pass" and f"layer height {ha:g} to {hb:g} mm" in res.summary
    res = call("gcode.compare", a=a, b=_tp(_box(4.8, hb, shell=99, infill=0.86)))
    assert res.data["solid_fill_short_layers"] == layers and res.verdict == "fail"
    res = call("gcode.compare", a=_tp(_box(12.0, ha)), b=_tp(_box(12.0, hb)), max_time_delta_pct=300)
    assert res.data["solid_fill_short_layers"] == res.data["layers_missing"] == res.data["layers_added"] == 0
    assert 0 < res.data["layers_judged"] < res.data["layers_b"] and res.verdict != "pass"


def test_a_part_moved_in_its_own_frame_is_the_same_print() -> None:
    """The same G-code, but the second model lies 5 mm higher and 0.5 mm further in x in its own coordinates, which
    the recorded placement takes back: nothing changed on the plate. Lost infill is still found."""
    text = _box(4.0)
    a, b = _tp(text), _tp(text, at=(109.5, 110), z0=5.0)
    res = call("gcode.compare", a=a, b=b)
    assert res.verdict == "pass" and res.summary == "no change" and res.data["layers_judged"] == 20
    res = call("gcode.compare", a=a, b=_tp(_drop_solid(text, 2), at=(109.5, 110), z0=5.0))
    assert res.data["solid_fill_short_layers"] == 1 and res.verdict == "fail"
    assert next(f for f in res.findings if f.code == "GCODE_SOLID_FILL_SHORT").at[2] == pytest.approx(5.6)


def test_recorded_slice_with_lost_layers() -> None:
    """The recorded OrcaSlicer comb (30 layers) against damaged copies: one layer without plastic, ten layers, and a
    file that ends after layer 15 but keeps the slicer's own time estimate. Compared with itself all 30 layers are
    judged and nothing changed."""
    text = COMB.read_text(encoding="utf-8")
    same = call("gcode.compare", a=str(COMB), b=str(COMB))
    assert same.verdict == "pass" and same.data["layers_judged"] == same.data["layers_b"] == 30
    ten = text
    for k in range(9, 19):
        ten = _empty(ten, k)
    end = text.index("; EXECUTABLE_BLOCK_END")
    cases = [(_empty(text, 15), 1, (3.0, 3.2)), (ten, 10, (1.8, 3.8)), (_cut(text, 15) + text[end:], 15, (3.0, 6.0))]
    for damaged, layers, z_mm in cases:
        res = call("gcode.compare", a=str(COMB), b=synth.toolpath_of(damaged))
        assert res.data["layers_missing"] == layers and res.verdict == "fail" and res.data["time_delta_pct"] == 0
        assert next(f for f in res.findings if f.code == "GCODE_LAYER_MISSING").z_mm == pytest.approx(z_mm)


def test_a_file_without_feature_names_lost_no_walls() -> None:
    """Without ;TYPE: comments nobody can tell walls from infill: no layer counts as printed without walls, and the
    verdict is no pass because the solid fill could not be compared."""
    text = COMB.read_text(encoding="utf-8")
    bare = "\n".join(line for line in text.splitlines() if not line.startswith(";TYPE:")) + "\n"
    res = call("gcode.compare", a=str(COMB), b=synth.toolpath_of(bare))
    assert res.data["layers_missing"] == 0 and res.data["layers_judged"] == 0 and res.verdict == "warn"
    assert "not compared" in res.summary
