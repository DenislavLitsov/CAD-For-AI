"""Acceptance of part.draft (section 8.4): 1 deg on the sides of a cube (a square frustum), names and tilt direction,
another neutral plane, and the rejected cases."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.part import draft as _draft  # noqa: F401 - registers part.draft
from cad_for_ai.ops.part import primitive as _primitive  # noqa: F401 - registers part.primitive
from cad_for_ai.testing import approx, call

pytestmark = pytest.mark.brep

REL = 1e-6  # declared accuracy of part ops
CUBE = "fixture:cube:kernel=brep"  # 10 mm, z 0..10


def frustum(a0: float, a1: float, h: float) -> float:
    """Volume of a square frustum with sides a0 and a1, height h: h/3 (a0^2 + a0 a1 + a1^2)."""
    return h / 3 * (a0 * a0 + a0 * a1 + a1 * a1)


def test_one_degree_on_the_sides_of_a_cube_is_a_frustum() -> None:
    """Sides drafted 1 deg about the bottom (the default neutral plane: z = 0, the lowest point along +z): the top
    shrinks to 10 - 2 x 10 tan 1 deg = 9.6509, V = 965.496."""
    res = call("part.draft", model=CUBE, faces="faces(parallel=z)", angle_deg=1)
    top = 10 - 20 * math.tan(math.radians(1))
    assert res.data["volume_mm3"] == approx(frustum(10, top, 10), rel=REL)


def test_drafted_faces_keep_names_and_tilt_toward_pull() -> None:
    """The four sides keep their names and their outward normals gain +z sin(1 deg) (they open toward pull +z,
    which measure.draft reads as +1 deg); pull -z with the neutral plane at the top tilts them the other way."""
    model = call("part.draft", model=CUBE, faces="faces(parallel=z)", angle_deg=1).models["out"]
    assert model.names.names() == [
        "cube.bottom",
        "cube.side[+x]",
        "cube.side[+y]",
        "cube.side[-x]",
        "cube.side[-y]",
        "cube.top",
    ]
    n = model.face_props(model.names.ids("cube.side[+x]")[0]).normal
    assert n[2] == pytest.approx(math.sin(math.radians(1)), abs=1e-9)
    assert n[0] == pytest.approx(math.cos(math.radians(1)), abs=1e-9)
    down = call("part.draft", model=CUBE, faces="faces(parallel=z)", angle_deg=1, pull="-z").models["out"]
    n = down.face_props(down.names.ids("cube.side[+x]")[0]).normal
    assert n[2] == pytest.approx(-math.sin(math.radians(1)), abs=1e-9)


def test_neutral_plane_at_the_top_grows_the_base() -> None:
    """Neutral plane z = 10 (the top keeps its 10 x 10 section): the base grows to 10 + 2 x 10 tan 1 deg."""
    res = call("part.draft", model=CUBE, faces="faces(parallel=z)", angle_deg=1, neutral="plane:z=10")
    base = 10 + 20 * math.tan(math.radians(1))
    assert res.data["volume_mm3"] == approx(frustum(base, 10, 10), rel=REL)


def test_a_face_along_pull_cannot_be_drafted_by_90() -> None:
    """angle_deg 90 is out of range (E_PARAM_RANGE); a spherical face cannot be drafted (E_PARAM_TYPE); 1 deg on the
    same cube passes (above)."""
    with pytest.raises(CadError) as err:
        call("part.draft", model=CUBE, faces="faces(parallel=z)", angle_deg=90)
    assert err.value.code == "E_PARAM_RANGE" and err.value.param == "angle_deg"
    ball = call("part.primitive", shape="sphere", r_mm=5, feature="ball").models["out"]
    with pytest.raises(CadError) as err:
        call("part.draft", model=ball, faces="ball.surface", angle_deg=1)
    assert err.value.code == "E_PARAM_TYPE" and err.value.param == "faces"
