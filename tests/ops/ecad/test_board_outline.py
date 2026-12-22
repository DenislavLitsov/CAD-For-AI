"""Mechanical PCB outlines, signed arcs, slots, drill transforms and units."""

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.plugins.contract import case_files_dir
from cad_for_ai.testing import call


def test_board_outline(ws):
    path = "board_100x80.kicad_pcb"
    (ws.root / path).write_bytes((case_files_dir() / path).read_bytes())
    r = call("ecad.board_outline", path=path)
    assert r.data["holes"] == 4 and r.data["thickness_mm"] == 1.6
    assert r.data["area_mm2"] == pytest.approx(8000 - 4 * math.pi * 1.6**2, rel=1e-10)
    assert len(r.models["out"].profiles()[0].holes) == 4
    assert r.models["out"].bbox()[1] == pytest.approx((100, 80, 0))


def test_footprint_slots_and_vias(ws):
    path = "board.kicad_pcb"
    (ws.root / path).write_text("""(kicad_pcb
        (gr_rect (start 0 0) (end 100 80) (layer "Edge.Cuts"))
        (gr_circle (center 30 35) (end 31 35) (layer "Edge.Cuts"))
        (gr_circle (center 67 22) (end 69 22) (layer "F.SilkS"))
        (footprint "MountingHole" (at 30 40 90)
           (pad "1" thru_hole circle (at 5 0 90) (drill 2))
           (pad "" np_thru_hole oval (at 0 20 90) (drill oval 6 2)))
        (via (at 5 10)(drill .4)))""")
    r = call("ecad.board_outline", path=path)
    # The circle and the rotated pad occupy a single hole.
    assert r.data["holes"] == 2
    assert r.data["area_mm2"] == pytest.approx(8000 - (4 * 2 + 2 * math.pi))
    holes = r.models["out"].profiles()[0].holes
    areas = [np.ptp(points, axis=0) for points in holes]
    assert any(np.allclose(span, [2, 6], atol=0.025) for span in areas)
    via = call("ecad.board_outline", path=path, include_vias=True, flip_y=True)
    assert via.data["area_mm2"] == pytest.approx(r.data["area_mm2"] - math.pi * 0.2**2)
    assert via.models["out"].bbox()[0] == pytest.approx([0, -80, 0])
    assert call("ecad.board_outline", path=path, include_drills=False).data["holes"] == 1


def test_half_circle(ws):
    path = "arched.kicad_pcb"
    (ws.root / path).write_text("""(kicad_pcb
      (gr_line (start 0 0)(end 10 0)(layer "Edge.Cuts"))
      (gr_arc (start 10 0)(mid 5 5)(end 0 0)(layer "Edge.Cuts")))""")
    r = call("ecad.board_outline", path=path)
    assert r.data["area_mm2"] == pytest.approx(math.pi * 25 / 2, abs=1e-8)
    assert r.models["out"].bbox()[1][1] == pytest.approx(5, abs=0.01)


def test_idf(ws):
    path = "demo.emn"
    (ws.root / path).write_text(""".HEADER
BOARD_FILE 3.0 "CAD" 2026.01.01 1
example THOU
.END_HEADER
.BOARD_OUTLINE ECAD
62
0 0 0 0
0 1000 0 0
0 1000 600 0
0 0 600 180
0 0 0 0
1 200 300 0
1 250 300 360
.END_BOARD_OUTLINE
.DRILLED_HOLES
100 800 300 PTH BOARD MTG ECAD
.END_DRILLED_HOLES""")
    r = call("ecad.board_outline", path=path)
    assert r.data["format"] == "idf" and r.data["holes"] == 2
    assert r.data["thickness_mm"] == pytest.approx(62 * 0.0254)
    assert r.data["area_mm2"] == pytest.approx((600000 + math.pi * (500**2 / 2 - 2 * 50**2)) * 0.0254**2)


@pytest.mark.parametrize(
    "bad",
    [
        "(pcb)",
        "(kicad_pcb",
        "(kicad_pcb (via (at 0 0)(drill 1)))",
        '(kicad_pcb (gr_circle(center 0 0)(end 0 0)(layer "Edge.Cuts")))',
        '(kicad_pcb (gr_line(start 0 0)(end 10 0)(layer "Edge.Cuts")))',
        '(kicad_pcb (gr_rect(start 0 0)(end 10 10)(layer "Edge.Cuts")) (gr_circle(center 50 50)(end 51 50)(layer "Edge.Cuts")))',
        '(kicad_pcb (gr_rect(start 0 0)(end 10 10)(layer "Edge.Cuts")) (gr_circle(center 1 1)(end 3 1)(layer "Edge.Cuts")))',
    ],
)
def test_invalid(ws, bad):
    path = "bad.kicad_pcb"
    (ws.root / path).write_text(bad)
    with pytest.raises(CadError) as err:
        call("ecad.board_outline", path=path)
    assert err.value.code != "E_INTERNAL"
