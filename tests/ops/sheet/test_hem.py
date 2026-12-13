"""Acceptance of sheet.hem (section 8.4) on fixture:part_sheet_l (t 2, r 2, K 0.5, outside legs 20 and 30, width
w 10; metal volume V_L = 42 x 20 + 30 pi = 934.248): open, flat, teardrop and rolled hems on the wall's tip edge,
their names, and the errors.

A hem adds a bend of inside radius rho and angle theta plus a straight leg l; with the thickened metal on the outside
of the reference (inside) surface the bend holds theta (rho + t/2) t w and the leg l t w (build123d's hem geometry):
- open, opening o: rho = o/2, theta = pi, l = width - (rho + t);
- flat: as open with rho = 0.001 (build123d MIN_BEND_RADIUS: two legs on each other cannot be modelled);
- teardrop, opening 0, width = 2 (r + t): theta = 3 pi/2, l = r (the leg ends on the sheet);
- rolled: l = 0, theta = 3 pi/2 + asin(r / (r + t)) (the furthest the curl turns before meeting the sheet)."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.sheet import hem as _hem  # noqa: F401 - registers sheet.hem
from cad_for_ai.ops.sheet import unfold as _unfold  # noqa: F401 - registers sheet.unfold
from cad_for_ai.testing import approx, call

pytestmark = pytest.mark.brep

REL = 1e-6
T, W = 2.0, 10.0
V_L = 42.0 * T * W + 30.0 * math.pi  # metal volume of fixture:part_sheet_l
SHEET_L = "fixture:part_sheet_l"


def added(rho: float, theta: float, leg: float) -> float:
    """theta (rho + t/2) t w + l t w."""
    return theta * (rho + 0.5 * T) * T * W + leg * T * W


def test_open_hem_adds_its_leg() -> None:
    """Open, width 8, opening 2: rho 1, l = 8 - 3 = 5: V = V_L + pi x 2 x 20 + 5 x 20 = 934.248 + 40 pi + 100 =
    1159.911; one bend; with K = 0.5 the blank holds the metal: flat area x t = V."""
    res = call("sheet.hem", model=SHEET_L, edge="fl.edge[tip]", kind="open", width_mm=8, opening_mm=2, feature="hm")
    assert res.data["bends"] == 1
    assert res.data["volume_mm3"] == approx(V_L + added(1.0, math.pi, 5.0), rel=REL)
    assert res.data["volume_mm3"] == approx(1159.911, abs=1e-3)
    flat = call("sheet.unfold", model=res.models["out"])
    assert flat.data["area_mm2"] * T == approx(res.data["volume_mm3"], rel=REL)


@pytest.mark.parametrize(
    ("params", "rho", "theta", "leg"),
    [
        ({"kind": "flat", "width_mm": 8}, 0.001, math.pi, 8.0 - 2.001),
        ({"kind": "teardrop", "width_mm": 8}, 2.0, 1.5 * math.pi, 2.0),
        ({"kind": "rolled", "radius_mm": 3}, 3.0, 1.5 * math.pi + math.asin(3.0 / 5.0), 0.0),
    ],
)
def test_hem_names_and_kinds(params: dict, rho: float, theta: float, leg: float) -> None:
    """flat (width 8): 934.248 + 1.001 pi x 20 + 5.999 x 20 = 1117.122; teardrop (width 8 = 2 (r + t), r 2):
    934.248 + 3 pi/2 x 3 x 20 + 2 x 20 = 1256.991; rolled (r 3): theta = 270 deg + asin(3/5) = 306.87 deg,
    934.248 + 5.35589 x 4 x 20 = 1362.719. The hem's faces are hm.hem[fl.edge[tip]] (numbered ~k when several), and
    every face of the L keeps its name."""
    res = call("sheet.hem", model=SHEET_L, edge="fl.edge[tip]", feature="hm", **params)
    assert res.data["bends"] == 1
    assert res.data["volume_mm3"] == approx(V_L + added(rho, theta, leg), rel=REL)
    names = res.models["out"].names.names()
    for kept in ("base.face", "fl.bend[base.edge[e]]", "fl.flange[base.edge[e]]"):
        assert kept in names
    hem_faces = [n for n in names if n.startswith("hm.hem[fl.edge[tip]]")]
    assert hem_faces and len(hem_faces) == len(names) - 3


def test_missing_width_and_plain_solid() -> None:
    """A flat hem without width_mm: E_PARAM_MISSING on width_mm; a plain solid: E_KERNEL_MISMATCH with the
    sheet.from_solid retry."""
    with pytest.raises(CadError) as info:
        call("sheet.hem", model=SHEET_L, edge="fl.edge[tip]", kind="flat")
    assert info.value.code == "E_PARAM_MISSING"
    assert info.value.param == "width_mm"
    with pytest.raises(CadError) as info:
        call("sheet.hem", model="fixture:box:kernel=brep", edge="edges(type=line)", width_mm=5)
    assert info.value.code == "E_KERNEL_MISMATCH"
    assert info.value.retry["op"] == "sheet.from_solid"


def test_unused_parameters_and_narrow_hems() -> None:
    """A flat hem with opening_mm 2 is E_PARAM_CONFLICT (flat takes width_mm only); a teardrop of width 6 with r 2,
    t 2 is narrower than 2 (r + t) = 8: E_PARAM_RANGE on width_mm with retry 8.8, which builds."""
    with pytest.raises(CadError) as info:
        call("sheet.hem", model=SHEET_L, edge="fl.edge[tip]", kind="flat", width_mm=8, opening_mm=2)
    assert info.value.code == "E_PARAM_CONFLICT" and info.value.param == "opening_mm"
    with pytest.raises(CadError) as info:
        call("sheet.hem", model=SHEET_L, edge="fl.edge[tip]", kind="teardrop", width_mm=6)
    assert info.value.code == "E_PARAM_RANGE" and info.value.retry == {"width_mm": 8.8}
    res = call("sheet.hem", model=SHEET_L, edge="fl.edge[tip]", kind="teardrop", **info.value.retry)
    assert res.data["bends"] == 1
