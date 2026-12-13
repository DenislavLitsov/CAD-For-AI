"""Cross-kernel agreement of the part.* and sheet.* results (ARCHITECTURE.md 2.5 rule 5, 12.1): the exact B-rep a
feature op builds and its tessellation (kernel.convert.to_mesh at 0.01 mm / 2 deg) agree in volume within the
tessellation bound (rel 4 (1 - cos 2 deg)) plus the ops' declared rel 1e-6, and every B-rep face name survives the
tessellation; a B-rep boolean (OCCT) and the same boolean of the tessellated operands (Manifold) agree within the
same bound. No measure.* op is called: volumes come from the models themselves."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import pytest

from cad_for_ai.ops.part import boolean as _boolean  # noqa: F401 - registers the ops used below
from cad_for_ai.ops.part import chamfer as _chamfer  # noqa: F401
from cad_for_ai.ops.part import extrude as _extrude  # noqa: F401
from cad_for_ai.ops.part import fillet as _fillet  # noqa: F401
from cad_for_ai.ops.part import hole as _hole  # noqa: F401
from cad_for_ai.ops.part import pattern as _pattern  # noqa: F401
from cad_for_ai.ops.part import primitive as _primitive  # noqa: F401
from cad_for_ai.ops.part import revolve as _revolve  # noqa: F401
from cad_for_ai.ops.part import shell as _shell  # noqa: F401
from cad_for_ai.testing import call, fixture_model

pytestmark = pytest.mark.brep

BAND = 4.0 * (1.0 - math.cos(math.radians(2.0))) + 1e-6  # tessellation bound (rel) + the ops' rel accuracy


def _box() -> Any:
    return call("part.primitive", shape="box", size_mm=[10, 20, 30], feature="box").models["out"]


def _bracket() -> Any:
    plate = call("part.extrude", profile="fixture:part_rect:w_mm=60,h_mm=40", distance_mm=8, feature="plate")
    holed = call(
        "part.hole", model=plate.models["out"], face="plate.end", at_mm=[[15, 0]], diameter_mm=10, feature="hole"
    )
    return call(
        "part.fillet", model=holed.models["out"], edges="edges(parallel=z,convex)", radius_mm=2, feature="round"
    ).models["out"]


def _filleted_box() -> Any:
    return call("part.fillet", model=_box(), edges="all", radius_mm=1, feature="round").models["out"]


def _chamfered_box() -> Any:
    return call("part.chamfer", model=_box(), edges="box.top^box.side[+x]", distance_mm=1, feature="cham").models["out"]


def _shelled_box() -> Any:
    return call("part.shell", model=_box(), open_faces="box.top", thickness_mm=1, feature="sh").models["out"]


def _ring() -> Any:
    return call("part.revolve", profile="fixture:part_ring_section", axis="z", feature="ring").models["out"]


def _patterned_plate() -> Any:
    tool = call("part.primitive", shape="cylinder", r_mm=2.5, h_mm=20, feature="pin").models["out"]
    return call(
        "part.pattern",
        model="fixture:part_plate",
        tool=tool,
        op="cut",
        linear={"n": 3, "step_mm": 15, "dir": "+x"},
        feature="pat",
    ).models["out"]


def _sheet_l() -> Any:
    model, _exact = fixture_model("part_sheet_l")
    return model


BUILDERS: dict[str, Callable[[], Any]] = {
    "bracket": _bracket,
    "fillet_all_edges": _filleted_box,
    "chamfer": _chamfered_box,
    "open_shell": _shelled_box,
    "revolved_ring": _ring,
    "pattern_cut": _patterned_plate,
    "sheet_l": _sheet_l,
}


def _volume(model: Any) -> float:
    from cad_for_ai.lib.part.features import volume_of

    return volume_of(model.solid())


@pytest.mark.parametrize("name", sorted(BUILDERS))
def test_tessellation_keeps_volume_and_names(name: str) -> None:
    """|V_mesh - V_brep| <= BAND x V_brep (chord error of a 0.01 mm / 2 deg tessellation: a facet cuts at most
    1 - cos(angle/2) of a curved wall's local radius from its volume, bounded by rel 4 (1 - cos 2 deg)), and the face
    names of the B-rep are all labels of the mesh (names are kept by kernel.convert.to_mesh)."""
    from cad_for_ai.kernel.convert import to_mesh

    brep = BUILDERS[name]()
    mesh = to_mesh(brep, tol_mm=0.01, angle_deg=2.0)
    v_brep = _volume(brep)
    assert abs(mesh.volume_mm3() - v_brep) <= BAND * v_brep
    assert set(brep.names.names()) <= set(mesh.names.names())


def test_brep_and_mesh_booleans_agree() -> None:
    """A 20 x 20 x 10 box minus a centred cylinder r 3 h 20: OCCT gives 4000 - 90 pi = 3717.257 (exact); Manifold on
    the two tessellations gives the same within BAND (the 2 deg polygon of the hole is larger than the true
    circle by at most rel 1 - cos 1 deg)."""
    from cad_for_ai.kernel.convert import to_mesh

    box = call("part.primitive", shape="box", size_mm=[20, 20, 10], feature="blk").models["out"]
    pin = call("part.primitive", shape="cylinder", r_mm=3, h_mm=20, feature="pin").models["out"]
    exact = call("part.boolean", a=box, b=pin, op="cut", feature="cut").data["volume_mm3"]
    assert exact == pytest.approx(4000.0 - 90.0 * math.pi, rel=1e-6)
    meshed = to_mesh(box, tol_mm=0.01, angle_deg=2.0).boolean(
        to_mesh(pin, tol_mm=0.01, angle_deg=2.0), "cut", feature="cut", expect_bodies=1
    )
    assert abs(meshed.volume_mm3() - exact) <= BAND * exact
    assert {"blk.top", "blk.bottom", "pin.wall"} <= set(meshed.names.names())
