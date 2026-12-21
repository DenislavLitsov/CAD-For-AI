"""Naming under change for every part.* op (ARCHITECTURE.md 2.6, risk 2 of section 14): the face names of a result do
not depend on the op's numeric parameters, a name that now matches several faces is never rebound silently to one of
them (E_REF_AMBIGUOUS for one-face parameters), and a tag whose face an op removes is dropped with W_TAG_LOST,
while a tag on a modified face survives."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.names import Name
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.ops.part import boolean as _reg_boolean  # noqa: F401 - registers the part ops used below
from cad_for_ai.ops.part import chamfer as _reg_chamfer  # noqa: F401
from cad_for_ai.ops.part import defeature as _reg_defeature  # noqa: F401
from cad_for_ai.ops.part import direct as _reg_direct  # noqa: F401
from cad_for_ai.ops.part import draft as _reg_draft  # noqa: F401
from cad_for_ai.ops.part import extrude as _reg_extrude  # noqa: F401
from cad_for_ai.ops.part import fillet as _reg_fillet  # noqa: F401
from cad_for_ai.ops.part import heal as _reg_heal  # noqa: F401
from cad_for_ai.ops.part import hole as _reg_hole  # noqa: F401
from cad_for_ai.ops.part import loft as _reg_loft  # noqa: F401
from cad_for_ai.ops.part import mirror as _reg_mirror  # noqa: F401
from cad_for_ai.ops.part import offset as _reg_offset  # noqa: F401
from cad_for_ai.ops.part import pattern as _reg_pattern  # noqa: F401
from cad_for_ai.ops.part import primitive as _reg_primitive  # noqa: F401
from cad_for_ai.ops.part import revolve as _reg_revolve  # noqa: F401
from cad_for_ai.ops.part import shell as _reg_shell  # noqa: F401
from cad_for_ai.ops.part import split as _reg_split  # noqa: F401
from cad_for_ai.ops.part import sweep as _reg_sweep  # noqa: F401
from cad_for_ai.ops.part import thread as _reg_thread  # noqa: F401
from cad_for_ai.testing import call, envelope, stub_op

pytestmark = pytest.mark.brep

M6 = {"d_mm": 6.0, "d2_mm": 5.35, "d1_mm": 4.917, "d3_mm": 4.773, "pitch_mm": 1.0}


def _box(dx: float = 0.0, align: str = "center") -> Any:
    size = [10 + dx, 20 + dx, 30 + dx]
    return call("part.primitive", shape="box", size_mm=size, align=align, feature="box").models["out"]


def _plate(t: float = 8.0) -> Any:
    return call("part.extrude", profile="fixture:part_rect:w_mm=60,h_mm=40", distance_mm=t, feature="plate").models[
        "out"
    ]


def _bracket(p: float) -> Any:
    holed = call("part.hole", model=_plate(), face="plate.end", at_mm=[[15 + 5 * p, 0]], diameter_mm=10, feature="hole")
    return call(
        "part.fillet", model=holed.models["out"], edges="edges(parallel=z,convex)", radius_mm=2 + p, feature="round"
    ).models["out"]


def _sweep(p: float) -> Any:
    prof = SketchModel(
        entities=[{"id": "e0", "type": "circle", "c": [-5 - p / 2, -10 - p / 2], "r": 1.0 + p / 4, "key": "c"}],
        plane=((0.0, 0.0, -15.0 - p / 2), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    )
    return call(
        "part.sweep", profile=prof, path="box.side[-x]^box.side[-y]", model=_box(p), op="new", feature="rod"
    ).models["out"]


def _thread(p: float) -> Any:
    blk = call("part.primitive", shape="box", size_mm=[20, 20, 10], feature="blk").models["out"]
    holed = call("part.hole", model=blk, face="blk.top", at_mm=[[0, 0]], diameter_mm=5, feature="h").models["out"]
    with stub_op("std.thread", returns=M6):
        return call("part.thread", model=holed, face="h.wall[0]", spec="M6x1", length_mm=5 + p, feature="thr").models[
            "out"
        ]


def _pattern(p: float) -> Any:
    tool = call("part.primitive", shape="cylinder", r_mm=2.5 - p / 4, h_mm=20, feature="pin").models["out"]
    linear = {"n": 3, "step_mm": 10 - 2 * p, "dir": "+x"}
    return call("part.pattern", model=_plate(), tool=tool, op="cut", linear=linear, feature="pat").models["out"]


def _boolean(p: float) -> Any:
    pin = call("part.primitive", shape="cylinder", r_mm=3 + p, h_mm=40, feature="pin").models["out"]
    return call("part.boolean", a=_box(), b=pin, op="cut", feature="cut").models["out"]


def _heal(p: float) -> Any:
    import build123d as bd

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.lib.part.roles import primitive_roles

    faces = [bd.Face(f.wrapped) for f in bd.Box(10 + p, 20, 30).faces()]
    loose = BrepModel.from_shape(bd.Compound(faces).wrapped, feature="loose", roles=primitive_roles("box"))
    return call("part.heal", model=loose, tol_mm=0.001 * (1 + 9 * p)).models["out"]


BUILDERS: dict[str, Callable[[float], Any]] = {
    "part.move_face": lambda p: call("part.move_face", model=_plate(), face="plate.end", distance_mm=1 + p).models[
        "out"
    ],
    "part.surface_fill": lambda p: call("part.surface_fill", boundary=f"fixture:part_rect:w_mm={10 + p}::all").models[
        "out"
    ],
    "part.thicken": lambda p: call("part.thicken", model="fixture:part_face", thickness_mm=1 + p, both=True).models[
        "out"
    ],
    "part.variable_fillet": lambda p: call(
        "part.variable_fillet", model=_box(), edge="box.side[+x]^box.side[+y]", radii_mm=[1 + p, 3]
    ).models["out"],
    "part.primitive": lambda p: _box(p),
    "part.extrude": lambda p: call(
        "part.extrude", profile="fixture:part_rect:w_mm=60,h_mm=40", distance_mm=8 + p, taper_deg=2 * p, feature="ex"
    ).models["out"],
    "part.revolve": lambda p: call(
        "part.revolve", profile=f"fixture:part_ring_section:r2_mm={20 + p}", angle_deg=270 - 30 * p, feature="rv"
    ).models["out"],
    "part.sweep": _sweep,
    "part.loft": lambda p: call(
        "part.loft",
        profiles=["fixture:part_rect:w_mm=20,h_mm=20", f"fixture:part_rect:w_mm={10 + p},h_mm={10 + p},z_mm={10 + p}"],
        ruled=True,
        feature="lf",
    ).models["out"],
    "part.fillet": _bracket,
    "part.chamfer": lambda p: call(
        "part.chamfer", model=_box(), edges="box.top^box.side[+x]", distance_mm=1 + p, feature="cham"
    ).models["out"],
    "part.shell": lambda p: call(
        "part.shell", model=_box(), open_faces="box.top", thickness_mm=1 + p / 2, feature="sh"
    ).models["out"],
    "part.draft": lambda p: call(
        "part.draft", model="fixture:cube:kernel=brep", faces="faces(parallel=z)", angle_deg=1 + 2 * p, feature="dr"
    ).models["out"],
    "part.hole": lambda p: call(
        "part.hole", model=_plate(), face="plate.end", at_mm=[[15 + 5 * p, 0]], diameter_mm=10 - 2 * p, feature="hole"
    ).models["out"],
    "part.thread": _thread,
    "part.pattern": _pattern,
    "part.mirror": lambda p: call("part.mirror", model=_box(p, align="min"), plane="yz", feature="mir").models["out"],
    "part.boolean": _boolean,
    "part.split": lambda p: call("part.split", model=_box(), plane=f"plane:z={4 + 3 * p}", feature="sp").models[
        "above"
    ],
    "part.offset": lambda p: call("part.offset", model=_box(), distance_mm=1 + p, feature="off").models["out"],
    "part.heal": _heal,
    "part.defeature": lambda p: call("part.defeature", model=_bracket(p), faces="faces(of=round)").models["out"],
}


@pytest.mark.parametrize("op", sorted(BUILDERS))
def test_names_survive_a_parameter_change(op: str) -> None:
    """The same op with other numbers (sizes, distances, radii, angles, positions, tolerances) gives exactly the same
    face names, every one a valid name of section 2.6 and unique."""
    first = BUILDERS[op](0.0).names.names()
    second = BUILDERS[op](1.0).names.names()
    assert first, op
    assert sorted(first) == sorted(second), op
    assert len(set(first)) == len(first)
    for n in first:
        Name.parse(n)


def test_every_op_has_a_naming_case() -> None:
    """The cases above cover every part.* op of WP-part except the reserved contracts."""
    from cad_for_ai.core.registry import active

    names = {s.name for s in active().specs() if s.name.startswith("part.") and s.stability != "planned"}
    assert names <= set(BUILDERS), sorted(names - set(BUILDERS))


def _pocketed() -> Any:
    """The 60 x 40 x 8 plate with a 10 wide slot across it: plate.end is split into plate.end~1 and plate.end~2."""
    slot = call(
        "part.extrude",
        profile="fixture:part_rect:w_mm=10,h_mm=50,z_mm=6",
        distance_mm=2,
        model=_plate(),
        op="cut",
        feature="slot",
    )
    return slot.models["out"]


@pytest.mark.parametrize(
    ("op", "params"),
    [
        ("part.hole", {"face": "plate.end", "at_mm": [[20, 0]], "diameter_mm": 3}),
        ("part.thread", {"face": "plate.end", "spec": "M6x1"}),
    ],
)
def test_a_split_face_is_never_rebound_to_one_piece(op: str, params: dict) -> None:
    """After the pocket, "plate.end" matches both pieces; a one-face parameter raises E_REF_AMBIGUOUS listing both
    candidates instead of picking one."""
    model = _pocketed()
    with stub_op("std.thread", returns=M6), pytest.raises(CadError) as info:
        call(op, model=model, **params)
    assert info.value.code == "E_REF_AMBIGUOUS"
    refs = sorted(c["ref"] for c in info.value.candidates)
    assert refs == ["plate.end~1", "plate.end~2"]


def test_extrude_until_a_split_face_is_ambiguous() -> None:
    """part.extrude until="plate.end" on the pocketed plate: E_REF_AMBIGUOUS, not a silent choice of one piece."""
    with pytest.raises(CadError) as info:
        call(
            "part.extrude",
            profile="fixture:part_rect:w_mm=4,h_mm=4,z_mm=20",
            distance_mm=-1,
            until="plate.end",
            model=_pocketed(),
            op="union",
        )
    assert info.value.code == "E_REF_AMBIGUOUS"


def test_tag_of_a_removed_face_is_lost_with_a_warning() -> None:
    """A tag on plate.end survives part.hole (the face is modified, not removed) without warnings; part.split keeping
    the lower half removes plate.end, so the tag is dropped with W_TAG_LOST and the other tag stays."""
    tagged = _plate().evolve(tags={"lid": "plate.end", "mount": "plate.start"})
    holed = call("part.hole", model=tagged, face="plate.end", at_mm=[[0, 0]], diameter_mm=5, feature="h")
    assert dict(holed.models["out"].tags) == {"lid": "plate.end", "mount": "plate.start"}
    env = envelope("part.hole", model=tagged, face="plate.end", at_mm=[[0, 0]], diameter_mm=5, feature="h")
    assert not [w for w in env.get("warn") or [] if w["code"] == "W_TAG_LOST"]
    env = envelope("part.split", model=tagged, plane="plane:z=4", keep="below", feature="sp")
    lost = [w for w in env.get("warn") or [] if w["code"] == "W_TAG_LOST"]
    assert len(lost) == 1 and "lid" in lost[0]["msg"]
    below = call("part.split", model=tagged, plane="plane:z=4", keep="below", feature="sp").models["out"]
    assert dict(below.tags) == {"mount": "plate.start"}


def test_defeaturing_a_tagged_blend_loses_the_tag() -> None:
    """A tag on one blend of fixture:bracket is lost (W_TAG_LOST) when part.defeature removes the blends; a tag on
    hole.wall[0] is kept."""
    from cad_for_ai.testing import fixture_model

    bracket, _exact = fixture_model("bracket", kernel="brep")
    tagged = bracket.evolve(tags={"corner": "round.blend[plate.side[e]^plate.side[n]]", "bore": "hole.wall[0]"})
    env = envelope("part.defeature", model=tagged, faces="faces(of=round)")
    lost = [w for w in env.get("warn") or [] if w["code"] == "W_TAG_LOST"]
    assert len(lost) == 1 and "corner" in lost[0]["msg"]
    out = call("part.defeature", model=tagged, faces="faces(of=round)").models["out"]
    assert dict(out.tags) == {"bore": "hole.wall[0]"}
