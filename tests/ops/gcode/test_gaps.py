"""gcode.gaps acceptance: exact bead gaps from volume widths, the bead-widening negative control, one body, and parts
that lie above each other."""

from __future__ import annotations

import math
from collections.abc import Callable

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.gcode import synth
from cad_for_ai.ops.gcode import gaps as _gaps  # noqa: F401 - registers gcode.gaps
from cad_for_ai.ops.gcode import read as _read  # noqa: F401 - registers the toolpath fixtures
from cad_for_ai.ops.gcode import twin as _twin  # noqa: F401 - registers gcode.twin
from cad_for_ai.testing import call, fixture_model


def test_gap_is_exact_from_volume_widths() -> None:
    """Two cubes 0.5 mm apart, outer walls w/2 inside each: the beads are gap = 0.5 mm apart edge to edge. With the
    joint-side walls at 1.3 x volume each widens by 0.3 A / h (A = h (w - h (1 - pi/4)), w 0.42, h 0.2), so the
    gap is 0.5 - 0.3 x 0.37708 = 0.38688 mm (the fixture's exact value), within 1e-4 mm (E decimals)."""
    res = call("gcode.gaps", toolpath="fixture:gcode_joint:gap_mm=0.5", model="fixture:two_boxes:gap_mm=0.5")
    assert res.data["min_bead_gap_mm"] == pytest.approx(0.5, abs=1e-4) and res.data["fused_pairs"] == 0
    assert res.data["pairs"]["rows"][0][:2] == ["box_a", "box_b"]
    _, exact = fixture_model("gcode_joint", gap_mm=0.5, widen=1.3)
    assert exact["bead_gap_mm"] == pytest.approx(0.5 - 0.3 * synth.bead_area(0.42, 0.2) / 0.2)
    wide = call("gcode.gaps", toolpath="fixture:gcode_joint:gap_mm=0.5,widen=1.3", model="fixture:two_boxes:gap_mm=0.5")
    assert wide.data["min_bead_gap_mm"] == pytest.approx(exact["bead_gap_mm"], abs=1e-4)


def test_widened_beads_fuse_and_nominal_pass() -> None:
    """R-gcode-0002's mechanism: a 0.35 mm joint whose facing walls carry twice their volume (;WIDTH still says
    0.42): each bead grows by A / h = 0.377 mm, the gap is 0.35 - 0.377 = -0.027 mm: fused, the check fails with
    GCODE_FUSED. Repaired (nominal volume): 0.35 mm, the check (>= 0.25) passes."""
    bad = call("gcode.gaps", toolpath="fixture:gcode_joint:gap_mm=0.35,widen=2", model="fixture:two_boxes:gap_mm=0.35")
    assert bad.data["min_bead_gap_mm"] == pytest.approx(0.35 - synth.bead_area(0.42, 0.2) / 0.2, abs=1e-4)
    assert bad.data["fused_pairs"] == 1 and bad.checks[0].status == "fail" and bad.findings[0].code == "GCODE_FUSED"
    good = call("gcode.gaps", toolpath="fixture:gcode_joint:gap_mm=0.35", model="fixture:two_boxes:gap_mm=0.35")
    assert good.data["min_bead_gap_mm"] == pytest.approx(0.35, abs=1e-4) and good.checks[0].status == "pass"
    assert not good.findings


def test_one_body_has_no_pairs() -> None:
    """A single body has no gaps between parts: min_bead_gap_mm null, no check."""
    res = call("gcode.gaps", toolpath="fixture:gcode_box", model="fixture:box:x_mm=20,y_mm=20,z_mm=2")
    assert res.data["min_bead_gap_mm"] is None and res.data["fused_pairs"] == 0 and not res.checks


def test_a_finding_names_the_narrowest_gap() -> None:
    """A 1.2 mm tongue stands 0.05 mm from the left cheek and 0.22 mm from the right one, or the other way round.
    The two spots lie within 2 mm, so they are one finding: at the 0.05 mm gap."""
    w, h = 0.42, 0.2
    for left, right in ((0.05, 0.22), (0.22, 0.05)):
        boxes = [(-8.0, 0.0), (left, left + 1.2), (left + 1.2 + right, left + 9.2 + right)]
        g = synth.GcodeWriter()
        for k in range(6):
            g.layer(round(h * (k + 1), 6), h)
            for x0, x1 in boxes:
                synth._walls_and_fill(g, (x0 + x1) / 2, 0.0, x1 - x0, 3.0, w, h, 2, "solid", "y", "+y")
        parts = [m3d.Manifold.cube((x1 - x0, 3, 6 * h)).translate((x0, -1.5, 0)) for x0, x1 in boxes]
        model = MeshModel.from_manifold(m3d.Manifold.batch_boolean(parts, m3d.OpType.Add), feature="joint")
        res = call("gcode.gaps", toolpath=synth.toolpath_of(g.text()), model=model)
        (narrow,) = (f for f in res.findings if f.code == "GCODE_GAP_NARROW")
        assert narrow.count == 2 and narrow.value == pytest.approx(0.05, abs=1e-3)
        assert narrow.value == pytest.approx(res.data["min_bead_gap_mm"]) and "0.05 mm apart" in narrow.hint
        tongue_side = left if left < right else left + 1.2
        assert narrow.at[0] == pytest.approx(tongue_side, abs=w)


class _Turned(synth.GcodeWriter):
    """Writes every path turned by 30 deg and moved to (120, 80)."""

    def __init__(self) -> None:
        super().__init__()
        c, s = math.cos(math.pi / 6), math.sin(math.pi / 6)
        self.plate = np.array([[c, -s, 0, 120.0], [s, c, 0, 80.0], [0, 0, 1, 0], [0, 0, 0, 1]])

    def path(self, pts: object, *args: object, **kwargs: object) -> None:
        super().path(np.asarray(pts) @ self.plate[:2, :2].T + self.plate[:2, 3], *args, **kwargs)


def _joint(gap_mm: float, *, h: float = 0.2, floor: float = 1.12, rails: bool = True) -> tuple[object, MeshModel, int]:
    """A slider (12 x 7 x 1.6 mm) gap_mm above the floor of its guide (20 x 9 mm), between two rails 0.4 mm beside it
    (or without rails), sliced as slicers do: a layer prints what the model holds at the middle of the layer. Returns
    the toolpath, the model and the number of empty layers under the slider."""
    top = floor + gap_mm + 1.6
    guide = [(-10.0, 10.0, 0.0, floor)] + ([(-10.0, -6.4, floor, top), (6.4, 10.0, floor, top)] if rails else [])
    slider = [(-6.0, 6.0, floor + gap_mm, top)]
    g = _Turned()
    empty = 0
    for k in range(math.ceil(top / h)):
        mid = (k + 0.5) * h
        parts = [(x0, x1, y) for boxes, y in ((guide, 9.0), (slider, 7.0)) for x0, x1, z0, z1 in boxes if z0 < mid < z1]
        empty += floor < mid < floor + gap_mm
        if parts:
            g.layer(round((k + 1) * h, 6), h)
        for x0, x1, y in parts:
            synth._walls_and_fill(g, (x0 + x1) / 2, 0.0, x1 - x0, y, 0.42, h, 2, "solid", "y" if k % 2 else "x", "+y")
    bodies = []
    for boxes, y in ((guide, 9.0), (slider, 7.0)):
        solids = [m3d.Manifold.cube((x1 - x0, y, z1 - z0)).translate((x0, -y / 2, z0)) for x0, x1, z0, z1 in boxes]
        bodies.append(m3d.Manifold.batch_boolean(solids, m3d.OpType.Add))
    model = MeshModel.from_manifold(m3d.Manifold.batch_boolean(bodies, m3d.OpType.Add), feature="joint")
    return synth.toolpath_of(g.text(), g.plate), model, empty


@pytest.mark.parametrize("rails", [True, False], ids=["between rails", "on a plate"])
@pytest.mark.parametrize(("gap_mm", "h"), [(0.15, 0.2), (0.16, 0.2), (0.2, 0.3), (0.1, 0.12)])
def test_parts_printed_on_each_other_are_fused(gap_mm: float, h: float, rails: bool) -> None:
    """The model has a gap in height smaller than one layer, and no layer's middle lies in it: the slider's first
    layer is printed on the guide's floor over 12 x 7 = 84 mm2. The pair is fused although the beads beside each other
    are 0.4 mm apart: gcode.gaps and gcode.twin fail and name the place, on the floor, inside the slider."""
    floor = {0.2: 1.12, 0.3: 1.4, 0.12: 1.15}[h]
    tp, model, empty = _joint(gap_mm, h=h, floor=floor, rails=rails)
    assert empty == 0
    for op in ("gcode.gaps", "gcode.twin"):
        res = call(op, toolpath=tp, model=model)
        assert res.verdict == "fail" and res.data["min_bead_gap_mm"] == 0.0
        assert next(c for c in res.checks if c.id == "gcode.min_bead_gap_mm").status == "fail"
        (fused,) = (f for f in res.findings if f.code == "GCODE_FUSED")
        assert "84 mm2" in fused.hint and fused.size == pytest.approx(0.25)
        x, y, z = fused.at
        assert abs(x) < 6 and abs(y) < 3.5 and z == pytest.approx(h * round(floor / h), abs=1e-6)
    res = call("gcode.gaps", toolpath=tp, model=model)
    assert res.data["fused_pairs"] == 1 and res.data["pairs"]["rows"][0][2:] == [0.0, round(floor / h), 0]
    assert "lie on each other" in res.summary and "84 mm2" in res.summary


def test_empty_layers_between_stacked_parts() -> None:
    """With one or two empty layers under the slider the parts come apart: no pair is fused, the reply gives the number
    of empty layers, and the gap is the 0.4 mm beside the slider. Without rails nothing lies beside the slider, so
    there is no gap to give, but the pair was looked at: pass."""
    for gap_mm, layers in ((0.25, 1), (0.45, 2)):
        tp, model, empty = _joint(gap_mm)
        assert empty == layers
        res = call("gcode.gaps", toolpath=tp, model=model)
        assert res.verdict == "pass" and not res.findings and res.data["fused_pairs"] == 0
        assert res.data["min_bead_gap_mm"] == pytest.approx(0.4, abs=1e-3)
        assert res.data["pairs"]["rows"][0][4] == layers and f"{layers} empty layer" in res.summary
    tp, model, _ = _joint(0.25, rails=False)
    res = call("gcode.gaps", toolpath=tp, model=model)
    assert res.data["min_bead_gap_mm"] is None and res.data["pairs"]["rows"][0][2:] == [None, None, 1]
    assert res.verdict == "pass" and res.summary.startswith("1 empty layer between")
    assert call("gcode.twin", toolpath=tp, model=model).verdict == "pass"


def _shells(*solids: m3d.Manifold) -> tuple[MeshModel, MeshModel]:
    """A model that holds solids as separate shells, as a downloaded mesh file does, and the one part they make; both
    turned by 20 deg and moved."""
    solids = tuple(s.rotate((0, 0, 20)).translate((40, -7, 3)) for s in solids)
    whole = m3d.Manifold.batch_boolean(list(solids), m3d.OpType.Add)
    verts, tris, count = [], [], 0
    for shell in (MeshModel.from_manifold(s, feature="shell") for s in solids):
        v, t, _ = shell.arrays()
        verts, tris, count = [*verts, v], [*tris, t + count], count + len(v)
    drawn = MeshModel.from_arrays(np.vstack(verts), np.vstack(tris), feature="figure")
    return drawn, MeshModel.from_manifold(whole, feature="figure")


def _box(x: float, y: float, z: float, at: tuple[float, float, float] = (0, 0, 0)) -> m3d.Manifold:
    return m3d.Manifold.cube((x, y, z)).translate(at)


DRAWN = {
    "a block standing on a plate": lambda: (_box(24, 16, 3), _box(9, 8, 5, (6, 4, 3))),
    "a post let into a plate": lambda: (_box(24, 16, 3), m3d.Manifold.cylinder(8, 3, 3, 48).translate((8, 7, 2.4))),
    "two blocks side by side": lambda: (_box(14, 12, 5), _box(9, 8, 5, (14, 2, 0))),
    "two blocks that overlap": lambda: (_box(14, 12, 5), _box(9, 8, 5, (13, 2, 0))),
}


@pytest.mark.parametrize("solids", list(DRAWN.values()), ids=list(DRAWN))
def test_bodies_that_touch_in_the_model_are_one_part(solids: Callable[[], tuple[m3d.Manifold, ...]]) -> None:
    """One part drawn as two shells that touch or overlap. The slicer prints them as one, as it should: no pair is
    fused and no gap is too narrow, but the reply says that the two make one part, in case they should move."""
    drawn, whole = _shells(*solids())
    assert drawn.bodies() == 2 and whole.bodies() == 1
    tp = synth.toolpath_of(synth.mesh_print(whole))
    res = call("gcode.gaps", toolpath=tp, model=drawn)
    assert res.verdict == "warn" and res.data["fused_pairs"] == 0 and res.data["min_bead_gap_mm"] is None
    assert res.data["pairs"]["rows"][0][2:] == [None, None, None] and "one part" in res.summary
    assert res.data["touching_pairs"] == 1
    (found,) = res.findings
    assert found.code == "GCODE_BODIES_TOUCH" and found.sev == "warn" and "unite" in found.hint
    twin = call("gcode.twin", toolpath=tp, model=drawn)
    assert twin.verdict == "warn" and [f.code for f in twin.findings] == ["GCODE_BODIES_TOUCH"]
    assert "1 pair(s) touch in the model" in twin.summary
    # the first step of the fix, then a union: one body, nothing left to warn about
    shells = call(found.fix["op"], model=drawn, **found.fix["with"]).models
    united = call("mesh.boolean", a=shells["part0"], b=shells["part1"], op="union").models["out"]
    assert united.volume_mm3() == pytest.approx(whole.volume_mm3(), rel=1e-6)
    assert call("gcode.twin", toolpath=tp, model=united).verdict == "pass"


def test_a_fused_joint_beside_shells_of_one_part() -> None:
    """A guide drawn as two shells carries a slider 0.05 mm above it: the guide's shells are one part, the slider is
    printed on the guide and stays a fault, although the gap is that small."""
    slider = _box(7, 5, 2, (7, 5, 8.05))
    drawn, whole = _shells(_box(24, 16, 3), _box(9, 8, 5, (6, 4, 3)), slider)
    assert drawn.bodies() == 3 and whole.bodies() == 2
    res = call("gcode.gaps", toolpath=synth.toolpath_of(synth.mesh_print(whole)), model=drawn)
    assert res.verdict == "fail" and res.data["fused_pairs"] == 1 and res.data["min_bead_gap_mm"] == 0
    assert res.data["touching_pairs"] == 1
    codes = {f.code: f for f in res.findings}
    assert set(codes) == {"GCODE_FUSED", "GCODE_BODIES_TOUCH"} and "35 mm2" in codes["GCODE_FUSED"].hint
    assert "one part" in res.summary and "fused" in res.summary


@pytest.mark.parametrize(("shift_mm", "verdict", "touching"), [(0.0, "pass", 0), (0.3, "fail", 0), (0.4, "warn", 1)])
def test_a_pin_that_touches_its_ring(shift_mm: float, verdict: str, touching: int) -> None:
    """A pin of 8 mm in a ring, 0.4 mm of gap all round. Shifted by 0.3 mm it leaves 0.1 mm on one side: too narrow.
    Shifted by 0.4 mm it touches the ring in the model. Then no pair is called fused, but the pin is stuck all the same,
    and `touching_pairs` says so."""
    ring = m3d.Manifold.cylinder(3, 9, 9, 96) - m3d.Manifold.cylinder(5, 4.4, 4.4, 96).translate((0, 0, -1))
    pin = m3d.Manifold.cylinder(3, 4, 4, 96).translate((shift_mm, 0, 0))
    drawn, whole = _shells(ring, pin)
    res = call("gcode.gaps", toolpath=synth.toolpath_of(synth.mesh_print(whole)), model=drawn)
    assert res.verdict == verdict
    assert (res.data["fused_pairs"], res.data["touching_pairs"]) == (0, touching)
    assert (res.data["min_bead_gap_mm"] is None) == bool(touching)
