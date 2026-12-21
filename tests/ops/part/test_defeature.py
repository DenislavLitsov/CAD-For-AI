"""Acceptance of part.defeature (section 8.4): removing the four blends of fixture:bracket gives 18571.682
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


def test_change_budget_limits_actual_material(ws):
    kwargs = {"model": BRACKET, "faces": "hole.wall[0]"}
    repaired = call("part.defeature", **kwargs, max_change_mm3="0.63 cm3", save_as="repaired")
    assert repaired.data["added_mm3"] == pytest.approx(200 * math.pi, abs=1e-5)
    assert repaired.data["removed_mm3"] == pytest.approx(0, abs=1e-5)
    assert repaired.data["changed_mm3"] == pytest.approx(200 * math.pi, abs=1e-5)
    assert repaired.data["bodies_before"] == repaired.data["bodies_after"] == 1
    before = ws.load("repaired@v1").version_hash()
    with pytest.raises(CadError) as err:
        call("part.defeature", **kwargs, max_change_mm3=628, save_as="repaired")
    assert err.value.param == "max_change_mm3"
    assert ws.load("repaired").version_hash() == before


def test_equal_volume_changes_do_not_cancel():
    import build123d as bd

    from cad_for_ai.lib.part.features import changed_volumes

    block = bd.Box(10, 10, 10)
    shifted = bd.Pos(1, 0, 0) * block
    assert changed_volumes(block.wrapped, shifted.wrapped, 1000, 1000) == pytest.approx([100, 100])


def test_removing_a_face_that_closes_nothing_fails() -> None:
    """plate.end bounds the part (no neighbour can grow over it): E_GEOM_OP_FAILED naming faces."""
    with pytest.raises(CadError) as err:
        call("part.defeature", model=BRACKET, faces="plate.end")
    assert err.value.code == "E_GEOM_OP_FAILED" and err.value.param == "faces"


@pytest.mark.parametrize(
    ("kind", "roles"),
    [
        ("simple", ["wall", "floor"]),
        ("tapped", ["wall", "tip"]),
        ("cbore", ["wall", "cbore_wall", "cbore_floor", "floor"]),
        ("csk", ["wall", "csk", "floor"]),
    ],
)
def test_blind_hole_requires_explicit_completion(kind, roles):
    from cad_for_ai.lib.part.features import volume_of

    block = call("part.primitive", shape="box", size_mm=[40, 20, 10], feature="blk").models["out"]
    holes = call(
        "part.hole",
        model=block,
        face="blk.top",
        at_mm=[[-10, 0], [10, 0]],
        depth_mm=8,
        feature="h",
        spec="M6",
        kind=kind,
    )
    source = holes.models["out"]
    before = volume_of(source.shape)
    missing = {f"h.{part}[0]" for part in roles}
    for selected in ("h.wall[0]", f"h.{roles[-1]}[0]"):
        with pytest.raises(CadError) as error:
            call("part.defeature", model=source, faces=selected)
        assert error.value.code == "E_PARAM_CONFLICT" and error.value.param == "faces"
        assert {candidate["ref"] for candidate in error.value.candidates} == missing - {selected}
    removed = call("part.defeature", model=source, faces="h.wall[0]", hole_policy="complete")
    assert set(removed.data["removed_refs"]) == missing
    assert set(removed.data["added_refs"]) == missing - {"h.wall[0]"}
    assert removed.data["faces_removed"] == len(roles)
    assert removed.data["volume_change_mm3"] == pytest.approx(holes.data["volume_removed_mm3"] / 2, rel=1e-6)
    assert ["blk.top", True] in removed.data["neighbours"]["rows"]
    remaining = set(removed.models["out"].names.names())
    assert not remaining.intersection(missing)
    assert all(f"h.{name}[1]" in remaining for name in roles)
    assert volume_of(source.shape) == before
    restored = call("part.defeature", model=removed.models["out"], faces="+".join(f"h.{name}[1]" for name in roles))
    assert restored.data["added_refs"] == []
    assert restored.data["volume_mm3"] == pytest.approx(8000, rel=1e-6)


def test_explicit_partial_edit_and_failed_group_leave_source_unchanged(ws):
    from cad_for_ai.lib.part.features import volume_of

    block = call("part.primitive", shape="box", size_mm=[20, 20, 10], feature="blk").models["out"]
    source = call(
        "part.hole", model=block, face="blk.top", at_mm=[[0, 0]], depth_mm=6, feature="h", diameter_mm=5
    ).models["out"]
    before = volume_of(source.shape)
    edit = call("part.defeature", model=source, faces="h.floor[0]", hole_policy="selected")
    assert edit.data["volume_change_mm3"] == pytest.approx(-math.pi * 2.5**2 * 4)
    with pytest.raises(CadError) as fault:
        call("part.defeature", model=source, faces="h.wall[0]+blk.top", hole_policy="complete", save_as="not_written")
    assert fault.value.code == "E_GEOM_OP_FAILED"
    assert volume_of(source.shape) == before and "not_written" not in ws.names()
