"""measure.volume acceptance (ARCHITECTURE.md 8.9): polygon-exact meshes, exact B-reps, bodies and voids."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.ops.measure import volume as _volume  # noqa: F401 - registers measure.volume
from cad_for_ai.testing import approx, call, envelope, fixture_model, polygon


def test_cube_and_prism_polygon_exact() -> None:
    """Cube 10: 1000. The 64-gon prism r 10 h 20: 64/2 r^2 sin(2 pi / 64) h (polygon-exact, not pi r^2 h)."""
    assert call("measure.volume", model="fixture:cube").data["volume_mm3"] == approx(1000.0)
    model, exact = fixture_model("prism", n=64, r_mm=10, h_mm=20)
    res = call("measure.volume", model=model)
    assert res.data["volume_mm3"] == approx(polygon(64).cylinder_mm3(10, 20)) == approx(exact["volume_mm3"])
    assert res.data["bodies"]["rows"] == [[0, approx(exact["volume_mm3"])]]


@pytest.mark.brep
def test_brep_exact_and_bodies() -> None:
    """B-rep cylinder r 5 h 20: 500 pi (exact); two_boxes: 2000 in 2 bodies of 1000 each."""
    res = call("measure.volume", model="fixture:cylinder:kernel=brep")
    assert res.data["volume_mm3"] == approx(500 * math.pi) and res.method == "exact_brep"
    two = call("measure.volume", model="fixture:two_boxes:kernel=brep")
    assert two.data["volume_mm3"] == approx(2000.0)
    assert [r[1] for r in two.data["bodies"]["rows"]] == [approx(1000.0), approx(1000.0)]


def test_hollow_sphere_void() -> None:
    """A hollow sphere is one body whose volume excludes the void: the fixture's exact (discrete revolution) value
    on the mesh; on the B-rep 4/3 pi (10^3 - 8^3)."""
    model, exact = fixture_model("hollow_sphere")
    res = call("measure.volume", model=model)
    assert res.data["volume_mm3"] == approx(exact["volume_mm3"]) and len(res.data["bodies"]["rows"]) == 1
    env = envelope("measure.volume", model="fixture:two_boxes")
    assert env["summary"] == "volume 2000 mm3 in 2 bodies"


@pytest.mark.brep
def test_hollow_sphere_brep() -> None:
    """4/3 pi (ro^3 - ri^3) with ro 10, ri 8."""
    res = call("measure.volume", model="fixture:hollow_sphere:kernel=brep")
    assert res.data["volume_mm3"] == approx(4 / 3 * math.pi * (1000 - 512))
