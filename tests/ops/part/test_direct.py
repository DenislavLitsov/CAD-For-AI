"""Direct edits checked against independent areas, volumes, boundary conditions and face names."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.part import direct as _direct  # noqa: F401
from cad_for_ai.ops.part import extrude as _extrude  # noqa: F401
from cad_for_ai.ops.part import hole as _hole  # noqa: F401
from cad_for_ai.testing import call

pytestmark = pytest.mark.brep
PLATE = "fixture:part_plate"
BOX = "fixture:box:kernel=brep"
EDGE = "box.side[+x]^box.side[+y]"


@pytest.mark.parametrize(
    ("face", "distance", "thickness"), [("plate.end", 2, 10), ("plate.start", -3, 5), ("plate.end", 0, 8)]
)
def test_move_face(face: str, distance: float, thickness: float) -> None:
    drilled = call("part.hole", model=PLATE, face="plate.end", at_mm=[[5, 0]], diameter_mm=8, feature="bore").models[
        "out"
    ]
    result = call("part.move_face", model=drilled, face=face, distance_mm=distance)
    assert result.data["volume_mm3"] == pytest.approx((60 * 40 - math.pi * 16) * thickness)
    updated = result.models["out"]
    assert drilled.names.names() == updated.names.names()
    assert updated.face_props(updated.names.ids("bore.wall[0]")[0]).area_mm2 == pytest.approx(8 * math.pi * thickness)
    assert drilled.face_props(drilled.names.ids("plate.end")[0]).centroid_mm[2] == pytest.approx(8)
    back = call("part.move_face", model=updated, face=face, distance_mm=-distance)
    assert back.data["volume_mm3"] == pytest.approx((60 * 40 - math.pi * 16) * 8)


@pytest.mark.parametrize("distance", [-4, 2])
def test_move_preserves_the_taper(distance: int) -> None:
    params = {"profile": "fixture:part_rect:w_mm=40,h_mm=40", "taper_deg": 10, "feature": "pad"}
    original = call("part.extrude", distance_mm=10, **params).models["out"]
    expected = call("part.extrude", distance_mm=10 + distance, **params)
    edited = call("part.move_face", model=original, face="pad.end", distance_mm=distance)
    assert edited.data["volume_mm3"] == pytest.approx(expected.data["volume_mm3"])
    assert edited.models["out"].names.names() == original.names.names()


def test_move_face_errors() -> None:
    for d in (-8, -10, 1e-10):
        with pytest.raises(CadError) as exc:
            call("part.move_face", model=PLATE, face="plate.end", distance_mm=d)
        assert exc.value.code in {"E_GEOM_OP_FAILED", "E_GEOM_EMPTY", "E_PARAM_RANGE"}
    drilled = call("part.hole", model=PLATE, face="plate.end", at_mm=[[5, 0]], diameter_mm=8, feature="bore").models[
        "out"
    ]
    with pytest.raises(CadError, match="curved"):
        call("part.move_face", model=drilled, face="bore.wall[0]", distance_mm=1)


def test_surface_fill() -> None:
    import build123d as bd

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.lib.part.features import volume_of

    circle = call("part.surface_fill", boundary="fixture:part_circle:r_mm=7,z_mm=3::all", feature="cap")
    assert circle.data["area_mm2"] == pytest.approx(49 * math.pi)
    assert (circle.data["bodies"], circle.data["open_edges"]) == (0, 1)
    assert circle.models["out"].names.names() == ["cap.patch"]
    shell = bd.Shell(bd.Box(10, 20, 30).faces().sort_by(bd.Axis.Z)[:-1])
    model = BrepModel.from_shape(shell, feature="open")
    loop = "+".join(model.edge_name(i) for i, adj in enumerate(model._topo().edge_faces) if len(adj) == 1)
    result = call("part.surface_fill", model=model, boundary=loop, feature="lid")
    assert result.data["area_mm2"] == pytest.approx(200)
    assert (result.data["bodies"], result.data["open_edges"]) == (1, 0)
    assert volume_of(result.models["out"].shape) == pytest.approx(6000)
    assert set(result.models["out"].names.names()) == set(model.names.names()) | {"lid.patch"}


def test_surface_fill_errors() -> None:
    with pytest.raises(CadError, match="open"):
        call("part.surface_fill", boundary="fixture:part_rect::e0+e1")
    with pytest.raises(CadError, match="already joined"):
        call("part.surface_fill", model=BOX, boundary=EDGE)


@pytest.mark.parametrize("both", [False, True])
def test_thicken(both: bool) -> None:
    import build123d as bd

    face = call("part.surface_fill", boundary="fixture:part_rect:w_mm=24,h_mm=9,z_mm=5::all").models["out"]
    result = call("part.thicken", model=face, thickness_mm=4, both=both)
    assert result.data["volume_mm3"] == pytest.approx(24 * 9 * 4)
    shape = bd.Compound.cast(result.models["out"].shape)
    assert shape.is_valid and len(shape.solids()) == 1
    assert shape.bounding_box().min.Z == pytest.approx(3 if both else 5)
    assert shape.bounding_box().max.Z == pytest.approx(7 if both else 9)


@pytest.mark.parametrize("both", [False, True])
def test_curved_thickness_and_connected_shell(both: bool) -> None:
    import build123d as bd

    from cad_for_ai.kernel.brep import BrepModel

    cylinder = bd.Cylinder(6, 10).faces().filter_by(bd.GeomType.CYLINDER)[0]
    wall = BrepModel.from_shape(cylinder, feature="wall")
    tube = call("part.thicken", model=wall, thickness_mm=1, both=both)
    r = 5.5 if both else 6
    assert tube.data["volume_mm3"] == pytest.approx(10 * math.pi * ((r + 1) ** 2 - r**2))
    shell = bd.Shell(bd.Box(10, 20, 30).faces().sort_by(bd.Axis.Z)[:-1])
    cup = call("part.thicken", model=BrepModel.from_shape(shell, feature="cup"), thickness_mm=1, both=both)
    a, b, c = (9, 19, 29.5) if both else (10, 20, 30)
    assert cup.data["volume_mm3"] == pytest.approx((a + 2) * (b + 2) * (c + 1) - a * b * c)


def test_thicken_errors() -> None:
    with pytest.raises(CadError, match="open surface"):
        call("part.thicken", model=PLATE, thickness_mm=2)
    with pytest.raises(CadError):
        call("part.thicken", model="fixture:part_face", thickness_mm=-1)


def test_variable_fillet() -> None:
    def blend(*values: float) -> float:
        res = call("part.variable_fillet", model=BOX, edge=EDGE, radii_mm=list(values), feature="rd")
        assert "rd.blend[" + EDGE + "]" in res.models["out"].names.names()
        return 6000 - res.data["volume_mm3"]

    expected = (1 - math.pi / 4) * 30
    assert blend(2, 2) == pytest.approx(expected * 4)
    ramp = blend(1, 3)
    assert expected < ramp < expected * 9 and ramp != pytest.approx(expected * 4)
    assert ramp == pytest.approx(blend(3, 1), rel=1e-5)
    assert expected < blend(1, 2, 1) < expected * 4


def test_variable_fillet_errors() -> None:
    for radii in ([1], [1, 0], [1, -2], [15, 16]):
        with pytest.raises(CadError) as exc:
            call("part.variable_fillet", model=BOX, edge=EDGE, radii_mm=radii)
        assert exc.value.code in {"E_PARAM_RANGE", "E_GEOM_OP_FAILED", "E_GEOM_EMPTY"}
    with pytest.raises(CadError, match="contours"):
        call("part.variable_fillet", model=BOX, edge="edges(parallel=z)", radii_mm=[1, 2])
