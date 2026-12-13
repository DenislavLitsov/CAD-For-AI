"""Acceptance of part.defeature (section 8.4, beta): removing the four blends of fixture:bracket gives 18571.682
(60 x 40 x 8 - 25 pi x 8), removing the hole, and a face that closes nothing."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.part import defeature as _defeature  # noqa: F401 - registers part.defeature
from cad_for_ai.testing import approx, call

pytestmark = pytest.mark.brep

REL = 1e-6  # declared accuracy of part ops
BRACKET = "fixture:bracket"  # V 19072 - 168 pi


def test_removing_the_bracket_blends() -> None:
    """The four round.blend faces (selected as faces(of=round)) removed: 19200 - 200 pi = 18571.682; the change is
    +4 (4 - pi) 8 = 27.469; the plate faces keep their names and no blend is left."""
    res = call("part.defeature", model=BRACKET, faces="faces(of=round)")
    assert res.data["faces_removed"] == 4
    assert res.data["volume_mm3"] == approx(19200 - 200 * math.pi, rel=REL)
    assert res.data["volume_change_mm3"] == approx(32 * (4 - math.pi), rel=1e-5)
    names = res.models["out"].names.names()
    assert not any(n.startswith("round.") for n in names)
    assert {"plate.end", "plate.side[e]", "hole.wall[0]"} <= set(names)


def test_removing_the_hole_and_names() -> None:
    """Removing hole.wall[0] (a measure.features ref) fills the hole: 18544.2124 + 25 pi x 8 = 19072 - 168 pi +
    200 pi; the blends stay."""
    res = call("part.defeature", model=BRACKET, faces="hole.wall[0]")
    assert res.data["volume_mm3"] == approx(19072 + 32 * math.pi, rel=REL)
    names = res.models["out"].names.names()
    assert "hole.wall[0]" not in names and "round.blend[plate.side[e]^plate.side[n]]" in names


def test_removing_a_face_that_closes_nothing_fails() -> None:
    """plate.end bounds the part (no neighbour can grow over it): E_GEOM_OP_FAILED naming faces."""
    with pytest.raises(CadError) as err:
        call("part.defeature", model=BRACKET, faces="plate.end")
    assert err.value.code == "E_GEOM_OP_FAILED" and err.value.param == "faces"
