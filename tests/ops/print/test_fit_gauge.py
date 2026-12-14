"""Acceptance tests of print.fit_gauge (section 8.6)."""

from __future__ import annotations

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call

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
