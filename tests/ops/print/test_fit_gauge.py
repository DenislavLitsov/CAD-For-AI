"""Acceptance tests of print.fit_gauge (section 8.6)."""

from __future__ import annotations

import math

import manifold3d
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call, polygon

FITS = [0.2, 0.25, 0.3, 0.35, 0.4, 0.5]


def _bodies_by_name(model: object, role: str) -> dict[str, object]:
    """The body of each <feature>.<role>[<fit>] face set, keyed by the fit text."""
    out = {}
    names = model.names  # type: ignore[attr-defined]
    for name in names.names():
        if f".{role}[" not in name:
            continue
        key = name.split("[", 1)[1].rstrip("]")
        labels = set(names.ids(name))
        for body in model.decompose():  # type: ignore[attr-defined]
            if labels & {int(x) for x in body.arrays()[2]}:
                out[key] = body
    return out


def test_pin_gaps_equal_labels() -> None:
    """Pin gauge with the default fits: one d6 64-gon pin per fit standing in a hole whose apothem is the pin's plus
    the fit (polygon-exact), so each pin's clearance, the kernel min_gap between that pin's body and the plate, equals
    its label (+- 1e-9, far inside the tessellation tolerance); the reported gaps agree; 7 bodies (plate + 6 pins),
    faces named pin[<fit>] and hole[<fit>], smallest fit first."""
    res = call("print.fit_gauge", fits_mm=list(reversed(FITS)), feature="gauge")
    rows = res.data["fits"]["rows"]
    assert [r[0] for r in rows] == FITS and all(r[1] == approx(r[0], abs=1e-9) for r in rows)
    model = res.models["out"]
    assert model.bodies() == 7
    pins = _bodies_by_name(model, "pin")
    plate = max(model.decompose(), key=lambda b: b.volume_mm3())
    for fit in FITS:
        key = f"{fit:g}"
        assert f"gauge.hole[{key}]" in model.names.names()
        assert pins[key].manifold.min_gap(plate.manifold, 2.0) == approx(fit, abs=1e-9)


def test_slot_and_hinge_gaps_equal_labels() -> None:
    """Slot gauge: a 4 mm key in a slot 4 + 2 fit wide (fit + 1 mm at the ends): min_gap key-plate = the fit. Hinge
    gauge: per fit a small pip hinge (a b a) with fit_radial = the fit (and wider face gaps): min_gap between its two
    parts = the fit; the parts are named hinge_a[<fit>] and hinge_b[<fit>]."""
    slot = call("print.fit_gauge", fits_mm=[0.2, 0.45], kind="slot")
    assert [r[1] for r in slot.data["fits"]["rows"]] == [approx(0.2, abs=1e-9), approx(0.45, abs=1e-9)]
    keys = _bodies_by_name(slot.models["out"], "key")
    plate = max(slot.models["out"].decompose(), key=lambda b: b.volume_mm3())
    assert keys["0.45"].manifold.min_gap(plate.manifold, 2.0) == approx(0.45, abs=1e-9)
    hinge = call("print.fit_gauge", fits_mm=[0.3, 0.5], kind="hinge")
    model = hinge.models["out"]
    assert model.bodies() == 4
    a, b = _bodies_by_name(model, "hinge_a"), _bodies_by_name(model, "hinge_b")
    for key, fit in (("0.3", 0.3), ("0.5", 0.5)):
        assert a[key].manifold.min_gap(b[key].manifold, 2.0) == approx(fit, abs=1e-9)
    assert [r[1] for r in hinge.data["fits"]["rows"]] == [approx(0.3, abs=1e-9), approx(0.5, abs=1e-9)]


def _solid_at(section: manifold3d.CrossSection, x: float, y: float) -> bool:
    probe = manifold3d.CrossSection.square((0.02, 0.02), center=True).translate((x, y))
    return not (section ^ probe).is_empty()


@pytest.mark.parametrize("kind", ["pin", "slot"])
def test_a_cut_corner_marks_the_smallest_fit(kind: str) -> None:
    """The plate has a 2 x 2 mm corner cut at 45 deg at the end of the smallest fit (low x, high y) and three sharp
    corners, whatever the order of the fits; the cut face is named mark and faces (-x, +y)."""
    res = call("print.fit_gauge", fits_mm=[0.5, 0.2, 0.3], kind=kind, feature="gauge")
    model = res.models["out"]
    (x0, y0, _), (x1, y1, _) = model.bbox()
    half = model.manifold.slice(2.0)
    corners = {
        (sx, sy): _solid_at(half, x, y)
        for sx, x in ((-1, x0 + 0.05), (1, x1 - 0.05))
        for sy, y in ((-1, y0 + 0.05), (1, y1 - 0.05))
    }
    assert corners == {(-1, -1): True, (-1, 1): False, (1, -1): True, (1, 1): True}
    for along, solid in ((0.95, False), (1.05, True)):  # the middle of the cut edge lies 1 mm from both sides
        assert _solid_at(half, x0 + along, y1 - along) is solid
    first = min(res.data["fits"]["rows"], key=lambda row: row[2])
    assert first[0] == 0.2 and abs(first[2] - x0) < abs(first[2] - x1)
    face = model.face_props(model.names.ids("gauge.mark")[0])
    assert face.type == "plane" and face.normal == approx((-math.sqrt(0.5), math.sqrt(0.5), 0.0), abs=1e-9)
    assert face.area_mm2 == approx(4.0 * math.hypot(2.0, 2.0))


def test_pin_plate_volume_by_hand() -> None:
    """Fits 0.2 and 0.5: pitch 6 + 2 x 0.5 + 5 = 12, plate 24 x 12 x 4 less the corner (2 x 2 / 2 x 4 = 8 mm3) and two
    64-gon holes whose apothem is the pin's plus the fit, plus two 6 mm high d6 pins."""
    n = 64
    cos = math.cos(math.pi / n)
    holes = sum(polygon(n).area_mm2((3.0 * cos + fit) / cos) for fit in (0.2, 0.5))
    want = (24.0 * 12.0 - 2.0 - holes) * 4.0 + 2.0 * polygon(n).cylinder_mm3(3.0, 6.0)
    assert call("print.fit_gauge", fits_mm=[0.2, 0.5]).models["out"].volume_mm3() == approx(want)


def _notches(body: object) -> list[float]:
    """The widths of the notches in the outer edge (high x) of a hinge sample's leaf a, along y."""
    (_, y0, _), (x1, y1, _) = body.bbox()  # type: ignore[attr-defined]
    section = body.manifold.slice(1.0)  # type: ignore[attr-defined]
    edge = manifold3d.CrossSection.square((0.02, y1 - y0)).translate((x1 - 0.5, y0)) - section
    spans = [piece.bounds() for piece in edge.decompose()]
    return sorted(round(b[3] - b[1], 6) for b in spans)


def test_loose_hinge_samples_can_be_told_apart() -> None:
    """Hinge samples leave the bed one by one and look alike, so the k-th one, counted from the smallest fit, has k
    notches 1 mm wide in the edge of leaf a. In a long gauge a notch 2.5 mm wide counts five. The notches belong to
    mark[<fit>] and change neither the gaps nor the number of bodies."""
    res = call("print.fit_gauge", fits_mm=list(reversed(FITS)), kind="hinge", feature="gauge")
    model = res.models["out"]
    leaves = _bodies_by_name(model, "hinge_a")
    assert {key: _notches(body) for key, body in leaves.items()} == {
        f"{f:g}": [1.0] * (i + 1) for i, f in enumerate(FITS)
    }
    marks = _bodies_by_name(model, "mark")
    assert {key: body.bbox() for key, body in marks.items()} == {key: body.bbox() for key, body in leaves.items()}
    assert model.bodies() == 12 and all(r[1] == approx(r[0], abs=1e-9) for r in res.data["fits"]["rows"])
    assert "1 to 6 notches" in res.summary
    many = [round(0.2 + 0.05 * i, 2) for i in range(14)]
    leaves = _bodies_by_name(call("print.fit_gauge", fits_mm=many, kind="hinge").models["out"], "hinge_a")
    counted = [sum(5 if w > 2.0 else 1 for w in _notches(leaves[f"{fit:g}"])) for fit in many]
    assert counted == list(range(1, 15))
    for body in leaves.values():
        lo, hi = body.bbox()
        assert np.ptp([lo[1], hi[1]]) >= 18.0  # the notches stay inside the edge: the leaf keeps both corners
        section = body.manifold.slice(1.0)
        assert _solid_at(section, hi[0] - 0.05, lo[1] + 0.05) and _solid_at(section, hi[0] - 0.05, hi[1] - 0.05)


def test_hinge_gauge_takes_every_fit_up_to_2_mm() -> None:
    """Hinge samples grow with their fit where they must (pins reaching max(1, fit) into the b knuckle across the
    fit + 0.1 face gap, knuckles long enough for both pockets, leaves reaching past the turning clearance), so fits of
    1.26 .. 2 mm build too: 3 samples of two bodies each, every sample's measured gap equal to its label."""
    res = call("print.fit_gauge", fits_mm=[1.26, 1.5, 2.0], kind="hinge")
    rows = res.data["fits"]["rows"]
    assert [r[0] for r in rows] == [1.26, 1.5, 2.0] and all(r[1] == approx(r[0], abs=1e-9) for r in rows)
    assert res.models["out"].bodies() == 6


def test_bad_fits() -> None:
    """Negative controls: an empty list, a fit of 0 or above 2 mm, and a repeated fit are E_PARAM_RANGE; the
    repaired list builds."""
    for fits in ([], [0.0, 0.2], [0.2, 2.5], [0.2, 0.2]):
        with pytest.raises(CadError) as info:
            call("print.fit_gauge", fits_mm=fits)
        assert info.value.code == "E_PARAM_RANGE" and info.value.param == "fits_mm"
    assert call("print.fit_gauge", fits_mm=[0.2, 0.3]).data["samples"] == 2
