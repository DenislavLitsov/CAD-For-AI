"""Acceptance of sheet.flange (section 8.4): the 90 deg L with outside legs 20 and 30 (metal volume, names of the
bend, the wall and the new free edges, names under a length change), the four bend positions against the developed
length, and the rejection of plain solids and inner edges.

Closed forms for a 90 deg flange of outside length b on a base face of length a (t thickness, r inside radius,
w width, K = 0.5 so the developed bend BA = pi/2 (r + t/2) is the mid-surface arc): with the bend's near tangent a
distance s back from the flanged edge, the flat length is L = (a - s) + BA + (b - (r + t)), where s = 0
(bend_outside), r (material_inside), r + t (material_outside) or BA/2 (center, build123d BendPosition), and the
metal volume is L t w (an annular sector of radii r, r + t holds pi/4 ((r + t)^2 - r^2) w = BA t w)."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.sheet import base as _base  # noqa: F401 - registers sheet.base
from cad_for_ai.ops.sheet import flange as _flange  # noqa: F401 - registers sheet.flange
from cad_for_ai.ops.sheet import unfold as _unfold  # noqa: F401 - registers sheet.unfold
from cad_for_ai.testing import approx, call

pytestmark = pytest.mark.brep

REL = 1e-6
T, R, A, B, W = 2.0, 2.0, 20.0, 30.0, 10.0
BA = math.pi / 2 * (R + 0.5 * T)  # 4.712389


def plate() -> object:
    """sheet.base of a 20 x 10 face (a = 20 along x, w = 10), t 2, r 2, K 0.5, feature base."""
    res = call(
        "sheet.base",
        profile="fixture:part_rect:w_mm=20,h_mm=10",
        thickness_mm=T,
        bend_radius_mm=R,
        k_factor=0.5,
        feature="base",
    )
    return res.models["out"]


def flat_length(s: float) -> float:
    """L = (a - s) + BA + (b - (r + t))."""
    return (A - s) + BA + (B - (R + T))


def test_l_bracket_outside_legs_and_metal_volume() -> None:
    """material_outside, b 30: 1 bend; V = (a + b - 2 (r + t)) t w + pi/4 ((r + t)^2 - r^2) w = 42 x 20 + 30 pi =
    934.248; it unfolds to a + b - BD = 46.7124 (BD = 2 (r + t) - BA = 3.28761)."""
    res = call(
        "sheet.flange", model=plate(), edge="base.edge[e]", length_mm=B, position="material_outside", feature="fl"
    )
    assert res.data["bends"] == 1
    expected = (A + B - 2 * (R + T)) * T * W + math.pi / 4 * ((R + T) ** 2 - R**2) * W
    assert expected == approx(840.0 + 30.0 * math.pi)
    assert res.data["volume_mm3"] == approx(expected, rel=REL)
    flat = call("sheet.unfold", model=res.models["out"])
    assert max(flat.data["flat_size_mm"]) == approx(A + B - (2 * (R + T) - BA), rel=REL)


def test_flange_names_and_new_free_edges() -> None:
    """The bend face is fl.bend[base.edge[e]] and the wall fl.flange[base.edge[e]]; base.face keeps its name; the new
    free edges are fl.edge[tip], fl.edge[end_a] and fl.edge[end_b]. A shorter wall (25) keeps every face and edge
    name (names survive a parameter change) and its volume drops by 5 t w = 100."""
    long = call(
        "sheet.flange", model=plate(), edge="base.edge[e]", length_mm=B, position="material_outside", feature="fl"
    )
    model = long.models["out"]
    assert model.names.names() == ["base.face", "fl.bend[base.edge[e]]", "fl.flange[base.edge[e]]"]
    edges = model.edge_name_list()
    for name in ("fl.edge[tip]", "fl.edge[end_a]", "fl.edge[end_b]"):
        assert edges.count(name) == 1, name
    short = call(
        "sheet.flange", model=plate(), edge="base.edge[e]", length_mm=25, position="material_outside", feature="fl"
    )
    assert short.models["out"].names.names() == model.names.names()
    assert sorted(short.models["out"].edge_name_list()) == sorted(edges)
    assert long.data["volume_mm3"] - short.data["volume_mm3"] == approx(5.0 * T * W, rel=1e-5)


@pytest.mark.parametrize(
    ("position", "s"),
    [("bend_outside", 0.0), ("material_inside", R), ("material_outside", R + T), ("center", BA / 2)],
)
def test_positions_shift_the_bend(position: str, s: float) -> None:
    """Flat lengths L = (a - s) + BA + (b - (r + t)): bend_outside 50.7124, material_inside 48.7124,
    material_outside 46.7124, center 48.3562; metal volume L t w (K = 0.5)."""
    res = call("sheet.flange", model=plate(), edge="base.edge[e]", length_mm=B, position=position, feature="fl")
    length = flat_length(s)
    assert res.data["volume_mm3"] == approx(length * T * W, rel=REL)
    flat = call("sheet.unfold", model=res.models["out"])
    assert max(flat.data["flat_size_mm"]) == approx(length, rel=REL)
    assert min(flat.data["flat_size_mm"]) == approx(W, rel=REL)


def test_plain_solid_and_inner_edge_are_rejected() -> None:
    """A plain solid is not a sheet: E_KERNEL_MISMATCH whose retry runs sheet.from_solid on it (8.4, 2.3). An edge
    between two faces (the bend's tangent edge) is not free: E_PARAM_TYPE on edge."""
    with pytest.raises(CadError) as info:
        call("sheet.flange", model="fixture:box:kernel=brep", edge="edges(type=line)", length_mm=10)
    assert info.value.code == "E_KERNEL_MISMATCH"
    assert info.value.retry == {"op": "sheet.from_solid", "with": {"model": "fixture:box:kernel=brep"}}
    bent = call(
        "sheet.flange", model=plate(), edge="base.edge[e]", length_mm=B, position="material_outside", feature="fl"
    )
    with pytest.raises(CadError) as info:
        call(
            "sheet.flange",
            model=bent.models["out"],
            edge="fl.bend[base.edge[e]]^fl.flange[base.edge[e]]",
            length_mm=10,
        )
    assert info.value.code == "E_PARAM_TYPE"
    assert info.value.param == "edge"


def test_too_short_a_flange_gets_a_retry() -> None:
    """length_mm 3 on the t 2, r 2 plate: a 90 deg wall measured from the outer virtual sharp needs more than the
    outer setback (r + t) tan 45 = 4: E_PARAM_RANGE on length_mm with retry 4 + t = 6, which builds."""
    with pytest.raises(CadError) as err:
        call("sheet.flange", model=plate(), edge="base.edge[e]", length_mm=3)
    assert err.value.code == "E_PARAM_RANGE" and err.value.param == "length_mm"
    assert err.value.retry == {"length_mm": 6.0}
    assert call("sheet.flange", model=plate(), edge="base.edge[e]", **err.value.retry).data["bends"] == 1
