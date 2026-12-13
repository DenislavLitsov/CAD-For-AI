"""Acceptance of sheet.from_solid (section 8.4): a 2 mm extruded L profile becomes a sheet part (thickness, one
bend, inside surface area, kept names), a solid of varying thickness is refused, and the result unfolds like a sheet
built with sheet.base + sheet.flange."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.sheet import from_solid as _from_solid  # noqa: F401 - registers sheet.from_solid
from cad_for_ai.ops.sheet import unfold as _unfold  # noqa: F401 - registers sheet.unfold
from cad_for_ai.testing import approx, call, fixture_model

pytestmark = pytest.mark.brep

REL = 1e-6
T, R, A, B, W = 2.0, 2.0, 20.0, 30.0, 10.0


def test_2mm_l_profile_gives_thickness_and_one_bend() -> None:
    """fixture:part_solid_l (outside legs 20 and 30, t 2, inside radius 2, width 10): thickness_mm 2.000, 1 bend;
    the inside surface is the two inside walls a - (t + r) = 16 and b - (t + r) = 26 plus the quarter arc pi r / 2:
    area = (42 + pi) x 10 = 451.416; the sheet keeps the solid's face names and records t 2, r 2, K 0.5."""
    res = call("sheet.from_solid", model="fixture:part_solid_l", feature="fs")
    assert res.data["thickness_mm"] == approx(T, rel=REL)
    assert res.data["bends"] == 1
    assert res.data["area_mm2"] == approx((A + B - 2 * (T + R) + math.pi * R / 2) * W, rel=REL)
    model = res.models["out"]
    solid, _exact = fixture_model("part_solid_l")
    assert set(model.names.names()) <= set(solid.names.names())
    params = model.sheet
    assert (params.thickness_mm, params.bend_radius_mm, params.k_factor) == (
        approx(T, rel=REL),
        approx(R, rel=REL),
        0.5,
    )


def test_varying_thickness_fails() -> None:
    """An L whose legs are 2 and 3 thick (a 20 x 10 x 2 plate and a 3 x 10 x 30 wall, both from the origin) is not
    a sheet: E_GEOM_OP_FAILED on model (re-thickening the found surface does not give the solid back)."""
    import build123d as bd

    from cad_for_ai.kernel.brep import BrepModel

    al = (bd.Align.MIN, bd.Align.MIN, bd.Align.MIN)
    shape = bd.Box(20, 10, 2, align=al) + bd.Box(3, 10, 30, align=al)
    model = BrepModel.from_shape(shape.wrapped, feature="uneven")
    with pytest.raises(CadError) as info:
        call("sheet.from_solid", model=model)
    assert info.value.code == "E_GEOM_OP_FAILED"
    assert info.value.param == "model"


def test_round_trip_unfolds_like_the_sheet() -> None:
    """sheet.unfold of the recognised L (K 0.5 by default) gives the developed length of part_sheet_l: a + b - BD =
    50 - (8 - pi/2 x 3) = 46.7124; k_factor 0.3 gives BA = pi/2 (2 + 0.6), L = 42 + BA = 46.0841."""
    res = call("sheet.from_solid", model="fixture:part_solid_l", feature="fs")
    flat = call("sheet.unfold", model=res.models["out"])
    assert max(flat.data["flat_size_mm"]) == approx(A + B - (2 * (R + T) - math.pi / 2 * (R + 0.5 * T)), rel=REL)
    k03 = call("sheet.from_solid", model="fixture:part_solid_l", k_factor=0.3, feature="fs")
    flat = call("sheet.unfold", model=k03.models["out"])
    assert max(flat.data["flat_size_mm"]) == approx(42.0 + math.pi / 2 * (R + 0.3 * T), rel=REL)


def test_outside_surface_unfolds_like_the_inside() -> None:
    """part_solid_l with surface=outside: the outer surface (bend radius r + t) is the reference, thickness 2 and 1
    bend as with the inside one, and the blank is the same, a + b - BD = 46.7124 (BD = 2 (r + t) - pi/2 (r + K t),
    K 0.5)."""
    res = call("sheet.from_solid", model="fixture:part_solid_l", surface="outside", k_factor=0.5, feature="fs")
    assert res.data["thickness_mm"] == approx(2.0, rel=REL) and res.data["bends"] == 1
    flat = call("sheet.unfold", model=res.models["out"])
    assert max(flat.data["flat_size_mm"]) == approx(A + B - (2 * (R + T) - math.pi / 2 * (R + 0.5 * T)), rel=REL)
