"""Acceptance of part.loft (section 8.4): a ruled square frustum, equal sections, and the one-section error."""

from __future__ import annotations

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.part import loft as _loft  # noqa: F401 - registers part.loft
from cad_for_ai.testing import approx, call

pytestmark = pytest.mark.brep

REL = 1e-6  # declared accuracy of part ops


def test_ruled_square_frustum() -> None:
    """20 x 20 at z = 0 to 10 x 10 at z = 10, ruled: V = h/3 (A1 + A2 + sqrt(A1 A2)) = 10/3 (400 + 100 + 200) =
    2333.333; roles start (z = 0), end (z = 10), side[0..3] (edge index of the first section)."""
    res = call(
        "part.loft",
        profiles=["fixture:part_rect:w_mm=20,h_mm=20", "fixture:part_rect:w_mm=10,h_mm=10,z_mm=10"],
        ruled=True,
        feature="fr",
    )
    assert res.data["volume_mm3"] == approx(7000.0 / 3.0, rel=REL)
    model = res.models["out"]
    assert set(model.names.names()) == {"fr.start", "fr.end", "fr.side[0]", "fr.side[1]", "fr.side[2]", "fr.side[3]"}
    assert model.face_props(model.names.ids("fr.end")[0]).centroid_mm[2] == pytest.approx(10, abs=1e-9)


def test_equal_sections_give_a_prism() -> None:
    """Two equal 20 x 20 sections 10 apart loft (smooth) into the prism 20 x 20 x 10 = 4000."""
    res = call(
        "part.loft",
        profiles=["fixture:part_rect:w_mm=20,h_mm=20", "fixture:part_rect:w_mm=20,h_mm=20,z_mm=10"],
    )
    assert res.data["volume_mm3"] == approx(4000.0, rel=REL)


def test_one_profile_is_rejected() -> None:
    """A loft needs two sections: one gives E_PARAM_RANGE naming profiles."""
    with pytest.raises(CadError) as err:
        call("part.loft", profiles=["fixture:part_rect"])
    assert err.value.code == "E_PARAM_RANGE" and err.value.param == "profiles"
