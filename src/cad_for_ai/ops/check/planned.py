"""Reserved contracts of the check namespace (section 2.1: manufacturing checks) and the fixtures their cases use.

Each @interface is a typed signature with its returned metrics and one analytic acceptance case; calling it gives
E_NOT_IMPLEMENTED whose fix is the scaffold command `cadforai plugin new x.<you> --implements check.<op>` plus any
provider of the plugin index. Fixtures: `cube_on_plate` (a cube standing on a plate: one hot spot), `stepped_shaft`
(two coaxial cylinders) and `t_joint` (a web plate over a base plate with a root gap); `t_slot` comes from
lib/heightmap/cnc.py, `chamfer_block`, `hollow_sphere` and `box` from the core.
"""

from __future__ import annotations

import math
from typing import Any

import manifold3d

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, Dir3, MeshIn, NonNegLength, Point2, PosLength, ProfileRef, SolidIn
from cad_for_ai.kernel.fixtures import fixture, sagitta_segments
from cad_for_ai.lib.heightmap import cnc as _cnc  # noqa: F401 - registers fixture:t_slot (the cnc5 case)


@fixture("cube_on_plate", kernels=("mesh",))
def _cube_on_plate(
    kernel: str, cube_mm: float = 20.0, plate_mm: float = 60.0, plate_t_mm: float = 5.0
) -> tuple[Any, dict[str, float]]:
    """A cube (cube.*) standing on the middle of a square plate (plate.*) on z = 0: V = P^2 t + c^3. The largest
    inscribed sphere sits at the cube's centre (0, 0, t + c / 2) with radius c / 2; the plate's walls are t."""
    from cad_for_ai.kernel.mesh import MeshModel

    c, p, t = float(cube_mm), float(plate_mm), float(plate_t_mm)
    if min(c, p, t) <= 0 or c >= p:
        raise CadError("E_PARAM_RANGE", "cube_on_plate: sizes > 0 and cube_mm < plate_mm", "pass a smaller cube")
    plate = MeshModel.from_manifold(
        manifold3d.Manifold.cube((p, p, t)).translate((-p / 2, -p / 2, 0.0)), feature="plate", roles_by_normal=True
    )
    cube = MeshModel.from_manifold(
        manifold3d.Manifold.cube((c, c, c)).translate((-c / 2, -c / 2, t)), feature="cube", roles_by_normal=True
    )
    model = plate.boolean(cube, "union", feature="cube_on_plate", expect_bodies=1)
    return model, {"volume_mm3": p * p * t + c**3, "hot_spot_r_mm": c / 2.0, "hot_spot_z_mm": t + c / 2.0}


@fixture("stepped_shaft", kernels=("mesh",))
def _stepped_shaft(
    kernel: str, d1_mm: float = 20.0, l1_mm: float = 30.0, d2_mm: float = 10.0, l2_mm: float = 20.0
) -> tuple[Any, dict[str, float]]:
    """A shaft along z from z = 0: d1 x l1 (big.*), then d2 x l2 (small.*), n-gons with n = sagitta_segments of each
    radius. Turnable about z with max_d = d1; V = l1 P(d1) + l2 P(d2) with P the n-gon areas."""
    from cad_for_ai.kernel.mesh import MeshModel

    d1, l1, d2, l2 = (float(v) for v in (d1_mm, l1_mm, d2_mm, l2_mm))
    if min(d1, l1, d2, l2) <= 0:
        raise CadError("E_PARAM_RANGE", "stepped_shaft sizes must be > 0", "pass positive sizes", param="d1_mm")
    n1, n2 = sagitta_segments(d1 / 2), sagitta_segments(d2 / 2)
    big = MeshModel.from_manifold(
        manifold3d.Manifold.cylinder(l1, d1 / 2, d1 / 2, n1), feature="big", role="wall", roles_by_normal=True
    )
    small = MeshModel.from_manifold(
        manifold3d.Manifold.cylinder(l2, d2 / 2, d2 / 2, n2).translate((0.0, 0.0, l1)),
        feature="small",
        role="wall",
        roles_by_normal=True,
    )
    model = big.boolean(small, "union", feature="stepped_shaft", expect_bodies=1)

    def area(d: float, n: int) -> float:
        return n / 2.0 * (d / 2) ** 2 * math.sin(2.0 * math.pi / n)

    return model, {"volume_mm3": l1 * area(d1, n1) + l2 * area(d2, n2), "max_d_mm": max(d1, d2)}


@fixture("t_joint", kernels=("mesh",))
def _t_joint(
    kernel: str, base_mm: float = 60.0, web_mm: float = 30.0, t_mm: float = 5.0, gap_mm: float = 1.5
) -> tuple[Any, dict[str, float]]:
    """Two plates t thick, 40 deep: a base (base.*) of width base_mm on z = 0 and a web (web.*) standing on its middle
    gap_mm above it (the root gap of a T-joint before welding): two bodies, root gap = gap_mm."""
    from cad_for_ai.kernel.mesh import MeshModel

    b, w, t, g = (float(v) for v in (base_mm, web_mm, t_mm, gap_mm))
    if min(b, w, t) <= 0 or g < 0 or t >= b:
        raise CadError("E_PARAM_RANGE", "t_joint: sizes > 0, gap >= 0", "pass positive sizes", param="t_mm")
    base = MeshModel.from_manifold(
        manifold3d.Manifold.cube((b, 40.0, t)).translate((-b / 2, -20.0, 0.0)), feature="base", roles_by_normal=True
    )
    web = MeshModel.from_manifold(
        manifold3d.Manifold.cube((t, 40.0, w)).translate((-t / 2, -20.0, t + g)), feature="web", roles_by_normal=True
    )
    model = base.boolean(web, "union", feature="t_joint")
    return model, {"volume_mm3": (b * t + t * w) * 40.0, "root_gap_mm": g}


@interface(
    "check.dmls",
    version="1.0.0",
    accepts=("mesh", "brep"),
    returns={
        "overhang_mm2": Metric("mm2", "projected area steeper than the printer's overhang limit", priority=0),
        "unsupported_downskin_mm2": Metric("mm2", "down-facing area without support", priority=0),
        "thin_wall_min_mm": Metric("mm", "thinnest wall"),
    },
    acceptance=[
        Case(
            params={"model": "fixture:chamfer_block:angle_deg=45,segments=24", "printer": "printer:dmls_generic"},
            expect={"overhang_mm2": (0.0, 0.0)},
            derivation="a 45 deg chamfer under a 45 deg rule: exact layer offsets, as check.fdm, give overhang 0",
        )
    ],
)
def dmls(ctx: Ctx, model: MeshIn, printer: ProfileRef) -> Result:  # type: ignore[empty-body]
    """Metal powder-bed (DMLS/SLM) check: overhangs, unsupported down-skin, thin walls.

    Args:
        model: the part as printed.
        printer: metal powder-bed printer profile (layer, overhang limit, minimum wall).

    Notes:
        Overhangs from exact layer offsets like check.fdm (a tessellated 45 deg chamfer reads 0). Reserved
        contract: plugins implement it (the printer kind's process enum needs a metal entry, core issue).
    """


@interface(
    "check.casting",
    version="1.0.0",
    accepts=("mesh", "brep"),
    returns={
        "hot_spots": Metric("count", "local maxima of the inscribed sphere over 1.5 x min_wall_mm", priority=0),
        "wall_min_mm": Metric("mm", "thinnest wall", priority=0),
        "area_below_draft_mm2": Metric("mm2", "area drafted less than 1 deg against the pull"),
    },
    acceptance=[
        Case(
            params={"model": "fixture:cube_on_plate", "pull": "+z", "min_wall_mm": 3},
            expect={"hot_spots": (1, 0.0), "wall_min_mm": (5.0, 1e-3)},
            derivation="largest inscribed sphere: one at the 20 mm cube's centre, r 10; the plate's wall is 5",
        )
    ],
)
def casting(ctx: Ctx, model: SolidIn, pull: Dir3 = "+z", min_wall_mm: PosLength = 3) -> Result:  # type: ignore[empty-body,assignment]
    """Metal casting check: hot spots (sections that solidify last), the thinnest wall, draft.

    Args:
        model: the cast part.
        pull: the pattern's pull direction.
        min_wall_mm: the thinnest wall that fills; hot spots are inscribed spheres over 1.5 x this.

    Notes:
        Hot spots are local maxima of the largest inscribed sphere. Reserved contract: plugins implement it.
    """


@interface(
    "check.turning",
    version="1.0.0",
    accepts=("mesh", "brep"),
    returns={
        "turnable": Metric("bool", "the part is a solid of revolution about the axis", priority=0),
        "max_d_mm": Metric("mm", "largest diameter about the axis (the stock diameter)", priority=0),
        "undercut_area_mm2": Metric("mm2", "area a lathe tool cannot reach from outside"),
    },
    acceptance=[
        Case(
            params={"model": "fixture:stepped_shaft", "axis": "+z"},
            expect={"turnable": (1, 0.0), "max_d_mm": (20.0, 1e-3), "undercut_area_mm2": (0.0, 0.0)},
            derivation="the axisymmetric profile of d20 x 30 + d10 x 20 about z: turnable, max_d = 20",
        )
    ],
)
def turning(ctx: Ctx, model: SolidIn, axis: Dir3 = "+z") -> Result:  # type: ignore[empty-body,assignment]
    """Lathe check: is it a solid of revolution about the axis, its stock diameter, undercuts.

    Args:
        model: the part.
        axis: the spindle axis.

    Notes:
        Compares the part with its revolved profile about the axis. Reserved contract: plugins implement it.
    """


@interface(
    "check.cnc5",
    version="1.0.0",
    accepts=("mesh", "brep"),
    returns={"inaccessible_area_mm2": Metric("mm2", "surface no tilted tool direction reaches", priority=0)},
    acceptance=[
        Case(
            params={"model": "fixture:t_slot", "machine": "machine:cnc_5axis_generic", "tilt_max_deg": 90},
            expect={"inaccessible_area_mm2": (0.0, 0.0)},
            derivation="a T-slot fails 3-axis access from -z (320 mm2); with 90 deg tilts side access reaches it",
        )
    ],
)
def cnc5(ctx: Ctx, model: SolidIn, machine: ProfileRef, tilt_max_deg: Angle = 90) -> Result:  # type: ignore[empty-body]
    """5-axis milling access: surface no tool direction within tilt_max_deg reaches.

    Args:
        model: the part.
        machine: machine profile with 5 axes and its tools.
        tilt_max_deg: the largest tilt of the tool from the machine's z axis.

    Notes:
        check.cnc's access rule over every tool direction within the tilt cone. Reserved contract: plugins
        implement it.
    """


@interface(
    "check.mjf",
    version="1.0.0",
    accepts=("mesh", "brep"),
    returns={
        "trapped_powder_volume_mm3": Metric("mm3", "powder sealed in voids without an escape hole", priority=0),
        "min_wall_mm": Metric("mm", "thinnest wall", priority=0),
        "escape_holes": Metric("count", "holes into cavities of at least the printer's minimum"),
    },
    acceptance=[
        Case(
            params={"model": "fixture:hollow_sphere", "printer": "printer:sls_generic_pa12"},
            expect={"trapped_powder_volume_mm3": (2144.661, 0.02), "escape_holes": (0, 0.0)},
            derivation="hollow sphere 10/8 without escape holes traps its cavity, 4/3 pi 8^3 = 2144.661 mm3",
        )
    ],
)
def mjf(ctx: Ctx, model: MeshIn, printer: ProfileRef) -> Result:  # type: ignore[empty-body]
    """Multi Jet Fusion print check: trapped powder, the thinnest wall and escape holes.

    Args:
        model: the part as printed.
        printer: powder-bed fusion printer profile (min_wall_mm, min_escape_hole_mm).

    Notes:
        Like check.sls with the fusing agent's limits. Reserved contract: plugins implement it.
    """


@interface(
    "check.weld",
    version="1.0.0",
    accepts=("mesh", "brep"),
    returns={
        "gap_max_mm": Metric("mm", "largest root gap of the welds", priority=0),
        "access_ok": Metric("bool", "every weld can be reached by the torch", priority=0),
    },
    acceptance=[
        Case(
            params={
                "model": "fixture:t_joint",
                "welds": [{"a": "base.top", "b": "web.bottom", "type": "fillet"}],
                "max_gap_mm": 1.0,
            },
            expect={"gap_max_mm": (1.5, 1e-6), "access_ok": (1, 0.0)},
            derivation="a T-joint with a 1.5 mm root gap: measured gap 1.500 > the 1.0 mm rule (verdict fail)",
        )
    ],
)
def weld(ctx: Ctx, model: SolidIn, welds: list[dict], max_gap_mm: NonNegLength = 1.0) -> Result:  # type: ignore[empty-body]
    """Weld preparation check: root gaps of the listed welds and torch access.

    Args:
        model: the weldment (its parts as bodies).
        welds: one dict per weld: a and b (the faces it joins) and type (fillet, butt, ...).
        max_gap_mm: the largest root gap allowed.

    Notes:
        The gap is the distance between a and b along the weld. Reserved contract: plugins implement it.
    """


@interface(
    "check.thermoform",
    version="1.0.0",
    accepts=("mesh", "brep"),
    returns={
        "draw_ratio": Metric("ratio", "areal draw ratio: formed area / blank area", priority=0),
        "min_thickness_ratio": Metric("ratio", "thinnest formed wall / sheet thickness", priority=0),
    },
    acceptance=[
        Case(
            params={"model": "fixture:box:x_mm=100,y_mm=100,z_mm=50", "sheet_mm": [100, 100]},
            expect={"draw_ratio": (3.0, 1e-6)},
            derivation="a 100 x 100 x 50 box mould from a 100 x 100 blank: (100^2 + 4 x 100 x 50) / 100^2 = 3.0",
        )
    ],
)
def thermoform(ctx: Ctx, model: SolidIn, sheet_mm: Point2, draw_ratio_max: float = 3.0) -> Result:  # type: ignore[empty-body]
    """Vacuum-forming check: areal draw ratio against the blank and the thinnest formed wall.

    Args:
        model: the mould (the formed shape).
        sheet_mm: the blank's size in x and y.
        draw_ratio_max: the largest areal draw ratio the sheet takes.

    Notes:
        Thickness thins by the local draw. Reserved contract: plugins implement it.
    """
