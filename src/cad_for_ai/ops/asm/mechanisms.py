"""Position and velocity analyses, multi-axis joints and radial cam contact."""

from __future__ import annotations

from typing import Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.extensions import fixture
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import AsmIn, Dir3, ModelRef, Point3, PosLength


@fixture("asm_four_bar", kernels=("asm",))
def _four_bar(kernel: str) -> tuple[Any, dict[str, float]]:
    """Four planar links along +x, open at the coupler and rocker tips. Their joint axes are parallel to +z."""
    import numpy as np

    from cad_for_ai.kernel.asm import AsmModel, Joint, PartRef
    from cad_for_ai.kernel.fixtures import get_fixture

    models, placements = {}, {}
    for name, start, length in (("ground", 0, 120), ("crank", 0, 40), ("coupler", 40, 100), ("rocker", 120, 80)):
        models[name], _ = get_fixture("box", x_mm=length, y_mm=4, z_mm=2)
        placements[name] = np.eye(4)
        placements[name][0, 3] = start + length / 2
    assembly = AsmModel(
        parts={name: PartRef(model.version_hash(), name) for name, model in models.items()},
        placements=placements,
        joints=(
            Joint("crank", "revolute", "ground", "crank", (0, 0, 0), (0, 0, 1)),
            Joint("coupler", "revolute", "crank", "coupler", (40, 0, 0), (0, 0, 1)),
            Joint("rocker", "revolute", "ground", "rocker", (120, 0, 0), (0, 0, 1)),
        ),
    ).with_parts(models)
    return assembly, {"rocker_at_90_deg": 109.349407845944}


@fixture("asm_eccentric_cam", kernels=("mesh",))
def _eccentric_cam(kernel: str) -> tuple[Any, dict[str, float]]:
    """Cam of radius 20 rotating about +z through the origin. At home the flat +x follower has its least lift."""
    from cad_for_ai.kernel.fixtures import get_fixture

    cam, _ = get_fixture("cylinder", r_mm=20, h_mm=5, segments=128)
    return cam.translate((-5, 0, 0)), {"lift_max_mm": 10.0}


@fixture("asm_free_lid", kernels=("asm",))
def _free_lid(kernel: str) -> tuple[Any, dict[str, float]]:
    """The two parts of asm_hinge at home without the hinge, ready for a new joint."""
    from cad_for_ai.kernel.fixtures import get_fixture

    assembly, exact = get_fixture("asm_hinge")
    return assembly.evolve(joints=()), dict(exact)


@op(
    "asm.solve",
    version="1.0.0",
    accepts=("asm",),
    returns={
        "residual_mm": Metric("mm", "largest remaining closure error", priority=0),
        "dof": Metric("count", "degrees of freedom left after applying the constraints", priority=0),
        "angles": Metric("table", "joint and angle_deg in assembly joint order", shape="table"),
        "pose": Metric("factor", "independent pose keys for replay in degrees or mm", shape="map"),
    },
    acceptance=[
        Case(
            {
                "asm": "fixture:asm_four_bar",
                "constraints": [
                    {"joint": "crank", "angle_deg": 90},
                    {"coincident": ["coupler", "rocker"], "points_mm": [[140, 0, 0], [200, 0, 0]], "branch": "open"},
                ],
            },
            {
                "angles[2].joint": ("rocker", 0),
                "angles[2].angle_deg": (109.349407845944, 1e-5),
                "residual_mm": (0, 1e-3),
            },
            "d = hypot(120, 40), rocker angle = atan2(40, -120) - acos((d^2 + 80^2 - 100^2)/(2 d 80))",
        )
    ],
    stability="stable",
    cost="slow",
    errors=["E_PARAM_RANGE", "E_PARAM_TYPE", "E_PARAM_CONFLICT", "E_GEOM_OP_FAILED", "E_TOO_LARGE", "E_UNIT_DIMENSION"],
    keywords=["kinematics", "four bar", "mechanism", "closed loop", "linkage", "solve constraints"],
    validated_by=[
        "tests/ops/asm/test_mechanisms.py::test_solve",
        "tests/ops/asm/test_mechanisms.py::test_mobility",
        "tests/ops/asm/test_mechanisms.py::test_no_closure",
    ],
)
def solve(ctx: Ctx, asm: AsmIn, constraints: list[dict]) -> Result:
    """Solve the joint angles of a closed linkage.

    Args:
        asm: open joint tree.
        constraints: fix a joint with joint and angle_deg, or close a loop with coincident (two part names),
            points_mm (two points in the home assembly frame) and branch (open or crossed).

    Notes:
        Drive free coordinates with angle_deg or distance_mm. Replay pose with asm.pose.
        For parallel revolutes, open and crossed choose opposite sides of the ordered line of pivots.
        Local Jacobian rank estimates remaining freedom. A bounded search may miss other solutions.
    """
    from cad_for_ai.lib.kin.closure import solve as close_loop

    data = close_loop(ctx, ctx.load(asm, "asm"), constraints)
    return Result(data=data, method="least_squares", accuracy={"abs_mm": 1e-6})


@op(
    "asm.velocity",
    version="1.0.0",
    accepts=("asm",),
    returns={
        "speed_mm_s": Metric("mm_s", "magnitude of the point velocity", priority=0),
        "velocity_mm_s": Metric("mm_s", "point velocity in assembly coordinates", shape="vec3"),
    },
    acceptance=[
        Case(
            {
                "asm": "fixture:asm_four_bar",
                "joint": "rocker",
                "rate": "60 deg/s",
                "part": "rocker",
                "point_mm": [170, 0, 0],
            },
            {"speed_mm_s": (52.35987755983, 1e-6), "velocity_mm_s[1]": (52.35987755983, 1e-6)},
            "radius 170 - 120 = 50 mm, omega = pi/3 rad/s, v = omega cross r along +y",
        )
    ],
    stability="stable",
    cost="fast",
    errors=["E_PARAM_RANGE", "E_PARAM_TYPE", "E_REF_NOT_FOUND", "E_UNIT_DIMENSION", "E_UNIT_UNKNOWN"],
    keywords=["instantaneous velocity", "linear speed", "rpm", "rotating point", "linkage velocity"],
    validated_by=[
        "tests/ops/asm/test_mechanisms.py::test_velocity",
        "tests/ops/asm/test_mechanisms.py::test_velocity_from_coupling",
        "tests/ops/asm/test_mechanisms.py::test_rate_errors",
    ],
)
def velocity(ctx: Ctx, asm: AsmIn, joint: str, rate: str, part: str, point_mm: Point3) -> Result:
    """Find a point's instantaneous velocity for one moving joint at home.

    Args:
        asm: assembly at its home pose.
        joint: driving joint.
        rate: signed angular or linear speed with units, for example 60 deg/s or 2 mm/s.
        part: part carrying the point.
        point_mm: location in the home assembly frame.

    Notes:
        One independent rate at the saved home pose. Driven coordinates follow their couplings.
        The point is in assembly coordinates. Use asm.pose first to evaluate a different pose.
    """
    from cad_for_ai.lib.kin.mechanisms import velocity as point_velocity

    data = point_velocity(ctx, ctx.load(asm, "asm"), joint, rate, part, point_mm)
    return Result(data=data, method="analytic", accuracy={"rel": 1e-9})


@op(
    "asm.cam_follower",
    version="1.0.0",
    returns={
        "lift_max_mm": Metric("mm", "maximum lift from the lowest follower position", priority=0),
        "lift": Metric("table", "angle_deg and lift_mm starting at zero degrees", shape="table"),
        "max_pressure_angle_deg": Metric("deg", "largest absolute pressure angle"),
        "roller_r_mm": Metric("mm", "roller radius, zero for flat and knife followers"),
        "step_deg": Metric("deg", "rotation between samples"),
        "profile_method": Metric("enum", "regular_circle or projected_edges"),
    },
    acceptance=[
        Case(
            {"cam": "fixture:asm_eccentric_cam", "follower": "flat"},
            {"lift_max_mm": (10, 1e-6), "lift[180].angle_deg": (180, 1e-6), "lift[180].lift_mm": (10, 1e-6)},
            "flat follower at +x, eccentricity 5 mm, lift = 5 (1 - cos theta) reaches 10 mm at 180 deg",
        )
    ],
    stability="stable",
    cost="slow",
    errors=["E_PARAM_RANGE", "E_PARAM_CONFLICT", "E_GEOM_EMPTY", "E_TOO_LARGE", "E_KERNEL_MISMATCH"],
    keywords=["cam lift", "contact profile", "pressure angle", "roller follower", "knife edge", "flat follower"],
    validated_by=["tests/ops/asm/test_mechanisms.py::test_cam", "tests/ops/asm/test_mechanisms.py::test_cam_errors"],
)
def cam_follower(
    ctx: Ctx,
    cam: ModelRef,
    follower: Literal["flat", "roller", "knife"],
    axis: Dir3 = "+z",
    steps: int = 360,
    roller_r_mm: PosLength | None = None,
    fit_circle: bool = True,
) -> Result:
    """Sample lift and pressure angle over one revolution of a cam.

    Args:
        cam: cam turning about the origin, with the follower on the +x side for a +z axis.
        follower: style of the translating follower.
        axis: rotation axis through the origin.
        steps: number of equal angular steps starting at the home position.
        roller_r_mm: roller radius for roller followers, default 1 mm.
        fit_circle: interpret a regular rim of at least 32 edges as circular. False keeps every facet.

    Notes:
        Projects the tessellation onto the axis-normal plane. Lift is relative to the sampled minimum.
        A flat follower spans the cam. A roller follows the outer offset envelope.
        Peaks between samples can be missed. Pressure at a sharp tip uses the least inclined touching edge.
    """
    from cad_for_ai.lib.kin.mechanisms import cam_profile

    data = cam_profile(ctx, ctx.load(cam, "mesh"), follower, axis, steps, roller_r_mm, fit_circle)
    return Result(data=data, method="sampled", accuracy={"abs_deg": 180.0 / steps})


@op(
    "asm.add_joint",
    version="1.0.0",
    accepts=("asm",),
    produces="asm",
    edits="asm",
    returns={
        "dof": Metric("count", "degrees of freedom of the new joint", priority=0),
        "coordinates": Metric("table", "independent key, unit and axis", shape="table"),
    },
    acceptance=[
        Case(
            {
                "asm": "fixture:asm_free_lid",
                "name": "pivot",
                "kind": "ball",
                "parent": "base",
                "child": "lid",
                "origin_mm": [0, 0, 10],
            },
            {"dof": (3, 0)},
            "a ball joint fixes the common point and leaves three independent rotations",
        )
    ],
    stability="stable",
    cost="slow",
    errors=["E_PARAM_RANGE", "E_PARAM_CONFLICT", "E_MODEL_INVALID", "E_REF_NOT_FOUND"],
    keywords=["motion", "ball and socket", "planar joint", "cylinder slide", "add pivot", "attach joint"],
    validated_by=[
        "tests/ops/asm/test_mechanisms.py::test_compound",
        "tests/ops/asm/test_mechanisms.py::test_rebase",
        "tests/ops/asm/test_mechanisms.py::test_attach_errors",
    ],
)
def add_joint(
    ctx: Ctx,
    asm: AsmIn,
    name: str,
    kind: Literal["cylindrical", "ball", "planar"],
    parent: str,
    child: str,
    origin_mm: Point3,
    axis: Dir3 = "+z",
) -> Result:
    """Attach a free child with a cylindrical, ball or planar joint.

    Args:
        asm: assembly to extend.
        name: new joint name. Ball joints take pose keys <name>.rx, <name>.ry and <name>.rz.
        kind: cylindrical (slide and turn), ball (three rotations) or planar (two slides and a turn).
        parent: reference part.
        child: part without an incoming joint.
        origin_mm: joint origin in the home assembly frame.
        axis: cylinder axis, ball reference axis or plane normal.

    Notes:
        Pose keys follow the joint name. Cylindrical uses .z and .rz, planar .x .y .rz, ball .rx .ry .rz.
        Use mm for slides and degrees for rotations. See coordinates for each local axis in the home frame.
    """
    from cad_for_ai.lib.kin.mechanisms import attach

    out, data = attach(ctx.load(asm, "asm"), name, kind, parent, child, origin_mm, axis)
    return Result(data=data, models={"out": out}, method="analytic", accuracy={"abs_mm": 1e-9})
