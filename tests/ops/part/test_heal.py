"""Acceptance of part.heal (section 8.4): loose faces of a box are sewn into a valid solid (the check solid.valid
passes), an open face stays invalid (the negative control fails), a valid solid is left alone."""

from __future__ import annotations

import pytest

from cad_for_ai.kernel.brep import BrepModel
from cad_for_ai.lib.part.roles import primitive_roles
from cad_for_ai.ops.part import heal as _heal  # noqa: F401 - registers part.heal
from cad_for_ai.testing import approx, call

pytestmark = pytest.mark.brep


def loose_box() -> BrepModel:
    """The six faces of a 10 x 20 x 30 box as a compound of unconnected faces (24 free edges), named loose.top ..."""
    import build123d as bd

    faces = [bd.Face(f.wrapped) for f in bd.Box(10, 20, 30).faces()]
    copies = [f.translate((0, 0, 0)) for f in faces]
    return BrepModel.from_shape(bd.Compound(copies).wrapped, feature="loose", roles=primitive_roles("box"))


def test_loose_box_faces_are_sewn_into_a_valid_solid() -> None:
    """Sewing at 0.001 closes all 24 free edges into 12 shared ones; the closed shell becomes a solid of 10 x 20 x
    30 = 6000; valid, the check solid.valid passes, and the faces keep their names."""
    res = call("part.heal", model=loose_box(), tol_mm=0.001)
    assert res.data["sewn"] == 24 and res.data["valid"] is True
    assert res.checks[0].id == "solid.valid" and res.checks[0].status == "pass"
    from cad_for_ai.lib.part.features import volume_of

    model = res.models["out"]
    assert volume_of(model.shape) == approx(6000.0, rel=1e-6)
    assert {"loose.top", "loose.bottom", "loose.side[+x]"} <= set(model.names.names())


def test_an_open_face_stays_invalid() -> None:
    """A single 20 x 30 face cannot become a solid: valid false, the check fails and the verdict is fail (the
    negative control of solid.valid)."""
    res = call("part.heal", model="fixture:part_face")
    assert res.data["valid"] is False
    assert res.checks[0].status == "fail" and res.verdict == "fail"


def test_a_valid_solid_is_left_alone() -> None:
    """A valid box: nothing sewn, nothing fixed, valid, verdict pass."""
    res = call("part.heal", model="fixture:box:kernel=brep")
    assert res.data == {"fixed_faces": 0, "fixed_edges": 0, "sewn": 0, "valid": True}
    assert res.verdict == "pass"
