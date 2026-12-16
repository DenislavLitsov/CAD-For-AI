"""gen.enclosure: a box with a screwed, snapped or sliding lid, from part.* and std.hole_spec (section 8.6)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import NonNegLength, Point3, PosLength

if TYPE_CHECKING:
    from cad_for_ai.kernel.model import Intent
    from cad_for_ai.kernel.sketch import SketchModel
    from cad_for_ai.lib.gen import enclosure as lib

SOURCE = "generator:gen.enclosure"


@op(
    "gen.enclosure",
    version="1.2.0",
    produces="brep",
    requires=("brep",),
    returns={
        "outer_mm": Metric("mm", "outer size of the closed box", shape="vec3", priority=0),
        "volume_mm3": Metric("mm3", "material volume of base and lid", priority=0),
        "lid_gap_mm": Metric("mm", "designed gap between the lid's lip (or plate) and the base", priority=1),
        "lid_engagement_mm": Metric("mm", "snap bead or slide rail engagement per side, null for screws"),
        "tap_depth_mm": Metric("mm", "cylindrical depth before the drill point, null without posts"),
        "fastener_pattern": Metric(
            "table", "post entry in assembly coordinates, tap drill and lid clearance", "table", 2
        ),
        "lid_travel_mm": Metric("mm", "full slide stroke in +X, null for a fastened or snap lid"),
        "base_min_wall_mm": Metric("mm", "thinnest designed wall behind base features"),
        "base_volume_mm3": Metric("mm3", "material volume of the base"),
        "lid_volume_mm3": Metric("mm3", "material volume of the separate lid"),
    },
    cost="slow",
    stability="beta",
    errors=("E_PARAM_RANGE",),
    keywords=("project box", "case", "housing", "electronics enclosure", "box with lid", "screw lid", "snap lid"),
    validated_by=(
        "tests/ops/gen/test_enclosure.py::test_screw_enclosure_calls",
        "tests/ops/gen/test_enclosure.py::test_snap_and_slide_calls",
        "tests/ops/gen/test_enclosure.py::test_plans_and_errors",
        "tests/ops/gen/test_enclosure.py::test_intermediates_save_as_tmp",
        "tests/ops/gen/test_enclosure.py::test_lid_engagement_and_drill_point_limits",
        "tests/integration/test_generated_mechanisms.py::test_slide_withdrawal_and_pinned_replay",
        "tests/integration/test_generated_mechanisms.py::test_screw_pattern_aligns_with_both_reopened_parts",
    ),
    examples=[
        Example(
            {"inner_mm": [50, 30, 20], "lid": "snap"},
            expect={"outer_mm[0]": (54.0, 1e-9), "outer_mm[1]": (34.0, 1e-9), "outer_mm[2]": (24.0, 1e-9)},
            note="inner 50 x 30 x 20 with 2 mm walls: outer 54 x 34 x 24, the lid snapped on",
        ),
        Example(
            {"inner_mm": [50, 30, 20], "lid": "slide"},
            expect={"lid_travel_mm": (52, 1e-8), "lid_gap_mm": (0.2, 1e-8)},
            note="Move the lid_slide joint from 0 to 52 mm to withdraw this lid through the open end.",
        ),
    ],
)
def enclosure(
    ctx: Ctx,
    inner_mm: Point3,
    wall_mm: PosLength = 2.0,
    lid: Literal["screw", "snap", "slide"] = "screw",
    fastener: str = "M3",
    corner_r_mm: NonNegLength = 2.0,
    clearance_mm: NonNegLength = 0.2,
) -> Result:
    """Box and lid around an inner space: screwed (corner posts), snapped (bead) or sliding lid.

    Args:
        inner_mm: inner space x, y, z.
        wall_mm: wall, floor and lid thickness.
        lid: screw (tapped posts), snap (beads in grooves) or slide.
        fastener: screw size (std.hole_spec; screw only).
        corner_r_mm: outer vertical edge radius, at most wall_mm (0: sharp).
        clearance_mm: gap between lid lip (or plate) and base.

    Notes:
        models.base, models.lid (printed outer face down) and models.out (assembly; intents <feature>_clearance
        and _min_wall). Outer = inner + 2 wall (slide: z + wall/2 + clearance). Steps save as <feature>_tmp_*.
        For a sliding lid, pose lid_slide in mm or sweep it from zero to lid_travel_mm.
    """
    import numpy as np

    from cad_for_ai.kernel.asm import AsmModel, Joint, PartRef
    from cad_for_ai.lib.gen import enclosure as lib

    ix, iy, iz = (float(v) for v in inner_mm)
    w, c = float(wall_mm), float(clearance_mm)
    feature = ctx.feature
    tap = None
    clearance_drill = None
    if lid == "screw":
        spec = ctx.call("std.hole_spec", size=str(fastener), kind="tap")
        tap = spec.data.get("tap_drill_mm")
        if not isinstance(tap, (int, float)) or tap <= 0:
            raise CadError(
                "E_PARAM_RANGE",
                f"std.hole_spec gives no tap drill for {fastener}",
                "pass a metric screw size such as M3",
                param="fastener",
            )
        clearance_drill = ctx.call("std.hole_spec", size=str(fastener), kind="clearance", fit="medium").data.get(
            "diameter_mm"
        )
        if not isinstance(clearance_drill, (int, float)) or clearance_drill <= 0:
            raise CadError(
                "E_PARAM_RANGE", f"no clearance size for {fastener}", "use a listed fastener", param="fastener"
            )
    p = lib.plan((ix, iy, iz), w, str(lid), c, None if tap is None else float(tap), float(corner_r_mm), clearance_drill)

    def step(op_name: str, name: str, **params: Any) -> Any:
        """A nested part op saved under a temporary name (its faces keep their feature's names)."""
        return ctx.call(op_name, save_as=f"{feature}_tmp_{name}", **params)

    ox, oy = p.outer[0], p.outer[1]
    ctx.progress(0.05, "base")
    res = step("part.primitive", "box", shape="box", size_mm=[ox, oy, p.base_h], align="min", feature=f"{feature}_base")
    base, base_v = res.models["out"], float(res.data.get("volume_mm3", ox * oy * p.base_h))
    res = step(
        "part.shell", "shell", model=base, open_faces=f"{feature}_base.top", thickness_mm=w, feature=f"{feature}_shell"
    )
    base, base_v = res.models["out"], float(res.data.get("volume_mm3", base_v))
    if p.round_edges:
        res = step(
            "part.fillet",
            "round",
            model=base,
            edges=_outer_edges(f"{feature}_base", p.round_edges),
            radius_mm=p.corner_r,
            feature=f"{feature}_round",
        )
        base, base_v = res.models["out"], float(res.data.get("volume_mm3", base_v))
    ctx.progress(0.3, "base features")
    if lid == "screw":
        h = p.post_size / 2.0
        sk = _rects([(x - h, y - h, x + h, y + h) for x, y in p.posts], w)
        res = step(
            "part.extrude", "posts", profile=sk, distance_mm=iz, model=base, op="union", feature=f"{feature}_posts"
        )
        base, base_v = res.models["out"], float(res.data.get("volume_mm3", base_v))
        for k, (x, y) in enumerate(p.posts):
            res = step(
                "part.hole",
                f"tap{k + 1}",
                model=base,
                face=f"face(near=({x:.6g},{y:.6g},{p.base_h:.6g}))",
                at_mm=[[x, y, p.base_h]],
                spec=str(fastener),
                kind="tapped",
                depth_mm=p.tap_depth,
                feature=f"{feature}_tap",
            )
            base = res.models["out"]
            base_v -= float(res.data.get("volume_removed_mm3", 0.0))
    elif lid == "snap":
        for k, (y, depth, x_start) in enumerate(p.beads):
            sk = _circle_on_x((x_start, y, p.lid_z - depth), lib.BEAD_R_MM + c)
            res = step(
                "part.extrude",
                f"groove{k + 1}",
                profile=sk,
                distance_mm=p.bead_len,
                model=base,
                op="cut",
                feature=f"{feature}_groove",
            )
            base, base_v = res.models["out"], float(res.data.get("volume_mm3", base_v))
    else:
        z0, z1 = p.groove_z
        sk = _rects(p.grooves, z0)
        res = step(
            "part.extrude",
            "grooves",
            profile=sk,
            distance_mm=z1 - z0,
            model=base,
            op="cut",
            feature=f"{feature}_groove",
        )
        base, base_v = res.models["out"], float(res.data.get("volume_mm3", base_v))
        assert p.end_cut is not None
        sk = _rects((p.end_cut,), z0)
        res = step(
            "part.extrude",
            "door",
            profile=sk,
            distance_mm=p.base_h - z0 + 1.0,
            model=base,
            op="cut",
            feature=f"{feature}_door",
        )
        base, base_v = res.models["out"], float(res.data.get("volume_mm3", base_v))
    ctx.progress(0.6, "lid")
    lid_model, lid_v = _lid(step, p, feature, str(fastener))
    base_m = ctx.load(base, "brep") if isinstance(base, str) else base
    lid_m = ctx.load(lid_model, "brep") if isinstance(lid_model, str) else lid_model
    place = np.asarray(p.lid_place, dtype=np.float64)
    joints = ()
    travel = None
    if p.lid == "slide":
        # The plate starts at X = wall + clearance. At full travel its
        # trailing edge has cleared the +X door by that same clearance.
        travel = ox - w
        joints = (Joint("lid_slide", "prismatic", "base", "lid", (w + c, oy / 2, p.lid_z), (1, 0, 0), (0, travel)),)
    asm = AsmModel(
        parts={
            "base": PartRef(base_m.version_hash(), f"{feature}-base"),
            "lid": PartRef(lid_m.version_hash(), f"{feature}-lid"),
        },
        placements={"lid": place},
        joints=joints,
        intents=tuple(_intents(feature, p)),
    ).with_parts({"base": base_m, "lid": lid_m})
    outer = [float(v) for v in p.outer]
    return Result(
        data={
            "outer_mm": outer,
            "volume_mm3": base_v + lid_v,
            "lid_gap_mm": c,
            "lid_engagement_mm": p.engagement,
            "tap_depth_mm": p.tap_depth,
            "lid_travel_mm": travel,
            "fastener_pattern": {
                "cols": ["at_mm", "tap_d_mm", "clearance_d_mm"],
                "rows": [[[x, y, p.base_h], tap, clearance_drill] for x, y in p.posts],
            },
            "base_min_wall_mm": p.thinnest_wall,
            "base_volume_mm3": base_v,
            "lid_volume_mm3": lid_v,
        },
        models={"base": base_m, "lid": lid_m, "out": asm},
        summary=(
            f"{lid} enclosure, outer {outer[0]:g} x {outer[1]:g} x {outer[2]:g} mm, wall {w:g}, "
            f"{(base_v + lid_v) / 1000.0:.2f} cm3"
        ),
        method="exact_brep",
        accuracy={"rel": 1e-6},
    )


def _outer_edges(box_feature: str, pairs: tuple[str, ...]) -> str:
    """Vertical edges of a part.primitive box (side faces side[+x] ... side[-y]) as one selector: "+x-y" is the
    edge where side[+x] meets side[-y]."""
    return "+".join(f"{box_feature}.side[{p[:2]}]^{box_feature}.side[{p[2:]}]" for p in pairs)


def _circle_on_x(centre: tuple[float, float, float], r: float) -> SketchModel:
    """A circle in the plane x = centre x (sketch u = y, v = z), extruded along +x."""
    from cad_for_ai.kernel.sketch import SketchModel

    x, y, z = centre
    return SketchModel(
        plane=((x, 0.0, 0.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)),
        entities=[{"id": "e0", "type": "circle", "c": [y, z], "r": r}],
    )


def _rects(rects: Any, z: float) -> SketchModel:
    """Rectangles (x0, y0, x1, y1) as closed polylines in the plane at height z."""
    from cad_for_ai.kernel.sketch import SketchModel

    entities = []
    for k, (x0, y0, x1, y1) in enumerate(rects):
        pts = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
        entities.append({"id": f"e{k}", "type": "polyline", "pts": pts, "closed": True})
    return SketchModel(plane=((0.0, 0.0, z), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)), entities=entities)


def _lid(step: Any, p: lib.EnclosurePlan, feature: str, fastener: str) -> tuple[Any, float]:
    """The lid in its print orientation (outer face on the bed, z 0..wall, the lip above) and its volume."""
    from cad_for_ai.lib.gen import enclosure as lib

    w, c = p.wall, p.clearance
    ox, oy = p.outer[0], p.outer[1]
    if p.lid == "slide":
        gd = w / 2.0
        size = [ox - (w + c), (p.inner[1] + 2 * gd) - 2 * c, w]
        res = step("part.primitive", "lid", shape="box", size_mm=size, align="min", feature=f"{feature}_lid")
        return res.models["out"], float(res.data.get("volume_mm3", size[0] * size[1] * size[2]))
    res = step("part.primitive", "lid", shape="box", size_mm=[ox, oy, w], align="min", feature=f"{feature}_lid")
    lid, vol = res.models["out"], float(res.data.get("volume_mm3", ox * oy * w))
    if p.corner_r > 0:
        res = step(
            "part.fillet",
            "lid_round",
            model=lid,
            edges="edges(parallel=z)",
            radius_mm=p.corner_r,
            feature=f"{feature}_lid_round",
        )
        lid, vol = res.models["out"], float(res.data.get("volume_mm3", vol))
    if p.lid == "screw":
        sk = _rects(p.lip_rects, w)
    else:
        assert p.lip_ring is not None
        sk = _rects(p.lip_ring, w)
    res = step("part.extrude", "lip", profile=sk, distance_mm=p.lip_h, model=lid, op="union", feature=f"{feature}_lip")
    lid, vol = res.models["out"], float(res.data.get("volume_mm3", vol))
    if p.lid == "snap":
        for k, (y, depth, x_start) in enumerate(p.beads):
            sk = _circle_on_x((x_start, y, w + depth), lib.BEAD_R_MM)
            res = step(
                "part.extrude",
                f"bead{k + 1}",
                profile=sk,
                distance_mm=p.bead_len,
                model=lid,
                op="union",
                feature=f"{feature}_bead",
            )
            lid, vol = res.models["out"], float(res.data.get("volume_mm3", vol))
    if p.lid == "screw":
        res = step(
            "part.hole",
            "holes",
            model=lid,
            face=f"{feature}_lid.bottom",
            at_mm=[[x, y, 0.0] for x, y in p.posts],
            spec=fastener,
            kind="simple",
            feature=f"{feature}_holes",
        )
        lid = res.models["out"]
        vol -= float(res.data.get("volume_removed_mm3", 0.0))
    return lid, vol


def _intents(feature: str, p: lib.EnclosurePlan) -> list[Intent]:
    from cad_for_ai.kernel.model import Intent
    from cad_for_ai.lib.pip.fit import guaranteed_gap

    if p.lid == "slide":
        pair = ("lid/all", f"base/faces(of={feature}_groove)")
    else:
        pair = (f"lid/faces(of={feature}_lip)", f"base/faces(of={feature}_shell)")
    return [
        Intent(
            f"{feature}_clearance",
            "clearance",
            pair,
            {"min_gap_mm": guaranteed_gap(p.clearance, 0.0) if p.clearance > 0.002 else 0.0},
            why="the lid fits the base with its designed gap",
            source=SOURCE,
        ),
        Intent(
            f"{feature}_min_wall",
            "min_wall",
            ("base/all",),
            {"min_mm": p.min_wall_mm},
            why=f"the base's thinnest designed wall is {p.thinnest_wall:g} mm",
            source=SOURCE,
        ),
    ]
