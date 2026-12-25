"""Three-axis CNC toolpaths and verified NC readback."""

from __future__ import annotations

import math
from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import register_finding
from cad_for_ai.core.extensions import fixture
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import (
    FaceSel,
    FileIn,
    FileOut,
    OneFace,
    PosLength,
    ProfileRef,
    Rpm,
    SolidIn,
    Speed,
    ToolpathIn,
)
from cad_for_ai.plugins import index as _index  # noqa: F401 - registers the plugin-index-1 schema
from cad_for_ai.plugins import scaffold as _scaffold  # noqa: F401 - registers E_SCAFFOLD_EXISTS

register_finding("CAM_UNCUT", unit="mm2", doc="a place too narrow for the cutter, beyond the inner corners it rounds")


@fixture("drill_plate", kernels=("mesh",))
def _drill_plate(kernel: str, n: int = 4, d_mm: float = 5, t_mm: float = 10) -> tuple[object, dict[str, float]]:
    """A 20n x 20 x t plate (plate.top ...) resting on z = 0 with n through holes of diameter d (hole.wall[k]) at
    x = 20k - 10(n - 1): V = 20n 20 t - n P t, A = 2 (400 n - n P) + 2 (20 n + 20) t + n p t, where P and p are the
    area and perimeter of the hole's s-gon (s = sagitta_segments(d / 2)); genus n."""
    import manifold3d as m3d

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel.fixtures import sagitta_segments
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import NameTable

    holes, d, t = int(n), float(d_mm), float(t_mm)
    if holes < 1 or not (0 < d < 19) or t <= 0:
        raise CadError("E_PARAM_RANGE", "drill_plate needs n >= 1, 0 < d_mm < 19 and t_mm > 0", "pass valid sizes")
    length, width = 20.0 * holes, 20.0
    plate = MeshModel.from_manifold(
        m3d.Manifold.cube((length, width, t), center=True).translate((0.0, 0.0, t / 2)),
        feature="plate",
        roles_by_normal=True,
    )
    seg = sagitta_segments(d / 2)
    for k in range(holes):
        x = 20.0 * k - 10.0 * (holes - 1)
        cylinder = m3d.Manifold.cylinder(t + 2.0, d / 2, d / 2, seg).translate((x, 0.0, -1.0))
        cutter = MeshModel.from_manifold(cylinder, feature="hole", role="wall")
        label = cutter.names.ids("hole.wall")[0]
        cutter = cutter.evolve(names=NameTable({label: f"hole.wall[{k}]"}))
        plate = plate.boolean(cutter, "cut", feature="drill", expect_bodies=1)
    r = d / 2
    poly_area = seg / 2 * r * r * math.sin(2 * math.pi / seg)
    poly_perimeter = 2 * seg * r * math.sin(math.pi / seg)
    exact = {
        "volume_mm3": length * width * t - holes * poly_area * t,
        "area_mm2": 2 * (length * width - holes * poly_area) + 2 * (length + width) * t + holes * poly_perimeter * t,
        "genus": float(holes),
        "faces": float(6 + holes),
        "segments": float(seg),
    }
    return plate, exact


@fixture("cnc_square", kernels=("toolpath",))
def _cnc_square(kernel: str, side_mm: float = 10, feed_mm_s: float = 10) -> tuple[object, dict[str, float]]:
    """A CNC toolpath of three cutting moves from the origin along three sides of a square: (0, 0) -> (s, 0) ->
    (s, s) -> (0, s) at z = 0 and feed f: cut length 3 s, time 3 s / f."""
    import numpy as np

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel.toolpath import CNC_COLUMNS, COLUMNS, ToolpathModel

    s, f = float(side_mm), float(feed_mm_s)
    if s <= 0 or f <= 0:
        raise CadError("E_PARAM_RANGE", "cnc_square needs side_mm > 0 and feed_mm_s > 0", "pass positive values")
    cols = {name: np.zeros(3) for name in (*COLUMNS, *CNC_COLUMNS)}
    cols["x0_mm"] = np.array([0.0, s, s])
    cols["y0_mm"] = np.array([0.0, 0.0, s])
    cols["x1_mm"] = np.array([s, s, 0.0])
    cols["y1_mm"] = np.array([0.0, s, s])
    cols["feed_mm_s"] = np.full(3, f)
    cols["kind"] = np.ones(3)  # cutting moves
    cols["tool"] = np.ones(3)
    cols["spindle_rpm"] = np.full(3, 10000.0)
    model = ToolpathModel(cols=cols, header={"process": "cnc", "source": "fixture:cnc_square"})
    return model, {"moves": 3.0, "cut_length_mm": 3 * s, "time_s": 3 * s / f}


@op(
    "cam.face",
    version="1.0.0",
    produces="toolpath",
    returns={
        "moves": Metric("count", "motion blocks"),
        "cut_length_mm": Metric("mm", "programmed feed path including plunges"),
        "rapid_length_mm": Metric("mm", "rapid travel distance"),
        "time_s": Metric("s", "time for feed moves only"),
        "preview": Metric("bool", "some feed or spindle settings are unspecified"),
        "safe_z_mm": Metric("mm", "rapid transfer height"),
        "levels": Metric("count", "depth levels"),
        "passes": Metric("count", "facing passes across the top face", priority=0),
        "coverage_ratio": Metric("ratio", "fraction of the top face the tool sweeps"),
    },
    acceptance=[
        Case(
            params={
                "model": "fixture:box:x_mm=50,y_mm=50,z_mm=10",
                "tool": "tool:endmill_6",
                "stepover_mm": 5,
                "depth_mm": 0.5,
            },
            expect={"passes": (10, 0.0), "coverage_ratio": (1.0, 1e-9)},
            derivation="a 50 mm wide face at a 5 mm stepover takes 50 / 5 = 10 passes; a d6 tool covers it fully",
        )
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_TYPE",
        "E_PARAM_RANGE",
        "E_PARAM_CONFLICT",
        "E_MODEL_INVALID",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "E_KERNEL_MISMATCH",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_PROFILE_INVALID",
        "W_ESTIMATE",
    ],
    keywords=["CNC face milling", "face mill", "parallel passes", "facing stock", "surface stock"],
    validated_by=["tests/ops/cam/test_mill.py::test_face", "tests/ops/cam/test_mill.py::test_bad_tool"],
    accepts=("mesh", "brep"),
)
def face(
    ctx: Ctx,
    model: SolidIn,
    tool: ProfileRef,
    stepover_mm: PosLength,
    depth_mm: PosLength,
    feed_mm_s: Speed | None = None,
    plunge_mm_s: Speed | None = None,
    spindle_rpm: Rpm | None = None,
    clearance_mm: PosLength = 5.0,
    stepdown_mm: PosLength | None = None,
) -> Result:
    """Facing toolpath over the top face of a part: parallel passes at a stepover.

    Args:
        model: the part or stock whose top face is faced.
        tool: tool profile (tool:<id>: d_mm, type).
        stepover_mm: distance between neighbouring passes (at most the tool diameter).
        depth_mm: material removed from the top.
        feed_mm_s: cutting feed. Default preview 10 mm/s for milling or 1 mm/s for drilling.
        plunge_mm_s: axial entry rate. Defaults to one third of the feed.
        spindle_rpm: clockwise speed. None omits the spindle start.
        clearance_mm: transfer height above the stock top.
        stepdown_mm: maximum depth per level. Defaults to the full cut depth.

    Notes:
        Faces the top XY planes along X. Check coverage_ratio. The count includes all depth levels.
        Starts at the work origin and retracts along Z. Unspecified feeds are illustrative. With no spindle speed the path is a preview and produces W_ESTIMATE. Verify setup and entry conditions separately.
    """
    from cad_for_ai.lib.cam import mill

    return mill.face(
        ctx, model, tool, stepover_mm, depth_mm, feed_mm_s, plunge_mm_s, spindle_rpm, clearance_mm, stepdown_mm
    )


@op(
    "cam.pocket",
    version="1.0.0",
    produces="toolpath",
    returns={
        "moves": Metric("count", "motion blocks"),
        "cut_length_mm": Metric("mm", "programmed feed path including plunges"),
        "rapid_length_mm": Metric("mm", "rapid travel distance"),
        "time_s": Metric("s", "time for feed moves only"),
        "preview": Metric("bool", "some feed or spindle settings are unspecified"),
        "safe_z_mm": Metric("mm", "rapid transfer height"),
        "levels": Metric("count", "depth levels"),
        "coverage_ratio": Metric("ratio", "fraction of the target region swept"),
        "removed_mm3": Metric("mm3", "material volume the pocket toolpath removes", priority=0),
        "min_wall_distance_mm": Metric("mm", "smallest distance from a tool centre to the pocket wall"),
        "uncut_area_mm2": Metric("mm2", "area of the target region that the cutter does not reach", priority=0),
    },
    acceptance=[
        Case(
            params={
                "model": "fixture:box:x_mm=20,y_mm=20,z_mm=5",
                "face": "box.top",
                "tool": "tool:endmill_6",
                "stepover_mm": 2.5,
                "depth_mm": 5,
            },
            expect={"min_wall_distance_mm": (3.0, 1e-9), "removed_mm3": (1961.3716694115408, 1e-6)},
            derivation="a 20 x 20 x 5 pocket cut with a d6 tool leaves r3 corners: (400 - 4 x 9 (1 - pi/4)) x 5",
        )
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_TYPE",
        "E_PARAM_RANGE",
        "E_PARAM_CONFLICT",
        "E_MODEL_INVALID",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "E_KERNEL_MISMATCH",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_PROFILE_INVALID",
        "W_ESTIMATE",
    ],
    keywords=["CNC pocket milling", "clear a pocket", "router", "inside corners"],
    findings=["CAM_UNCUT"],
    validated_by=[
        "tests/ops/cam/test_mill.py::test_pocket",
        "tests/ops/cam/test_mill.py::test_a_comb_and_the_gap_between_two_bodies_are_reported",
        "tests/ops/cam/test_mill.py::test_bad_tool",
    ],
    accepts=("mesh", "brep"),
)
def pocket(
    ctx: Ctx,
    model: SolidIn,
    face: OneFace,
    tool: ProfileRef,
    stepover_mm: PosLength,
    depth_mm: PosLength,
    feed_mm_s: Speed | None = None,
    plunge_mm_s: Speed | None = None,
    spindle_rpm: Rpm | None = None,
    clearance_mm: PosLength = 5.0,
    stepdown_mm: PosLength | None = None,
) -> Result:
    """Pocket toolpath clearing the region of one face down to a depth.

    Args:
        model: the part.
        face: the face whose outline bounds the pocket (its region is cleared).
        tool: tool profile (tool:<id>: d_mm, type).
        stepover_mm: distance between neighbouring passes.
        depth_mm: pocket depth below the face.
        feed_mm_s: cutting feed. Default preview 10 mm/s for milling or 1 mm/s for drilling.
        plunge_mm_s: axial entry rate. Defaults to one third of the feed.
        spindle_rpm: clockwise speed. None omits the spindle start.
        clearance_mm: transfer height above the stock top.
        stepdown_mm: maximum depth per level. Defaults to the full cut depth.

    Notes:
        Clears one horizontal top face with parallel passes and an offset finish. Measures the intersection of stock with swept cutter volume. Inside corners keep the tool radius.
        uncut_area_mm2 counts those corners and all places too narrow for the cutter. Only such places are a warning.
        Starts at the work origin and retracts along Z. Unspecified feeds are illustrative. With no spindle speed the path is a preview and produces W_ESTIMATE. Verify setup and entry conditions separately.
    """
    from cad_for_ai.lib.cam import mill

    return mill.pocket(
        ctx, model, face, tool, stepover_mm, depth_mm, feed_mm_s, plunge_mm_s, spindle_rpm, clearance_mm, stepdown_mm
    )


@op(
    "cam.contour",
    version="1.0.0",
    produces="toolpath",
    returns={
        "moves": Metric("count", "motion blocks"),
        "cut_length_mm": Metric("mm", "programmed feed path including plunges"),
        "rapid_length_mm": Metric("mm", "rapid travel distance"),
        "time_s": Metric("s", "time for feed moves only"),
        "preview": Metric("bool", "some feed or spindle settings are unspecified"),
        "safe_z_mm": Metric("mm", "rapid transfer height"),
        "levels": Metric("count", "depth levels"),
        "path_length_mm": Metric("mm", "length of the tool-centre path", priority=0),
        "uncut_area_mm2": Metric("mm2", "area beside the outline that the cutter does not reach", priority=0),
    },
    acceptance=[
        Case(
            params={
                "model": "fixture:box:x_mm=50,y_mm=30,z_mm=10",
                "tool": "tool:endmill_6",
                "depth_mm": 10,
                "side": "outside",
            },
            expect={"path_length_mm": (178.84955592153875, 1e-6)},
            derivation="outside a 50 x 30 rectangle the centre path of a d6 tool is 2 (50 + 30) + 2 pi 3",
        )
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_TYPE",
        "E_PARAM_RANGE",
        "E_PARAM_CONFLICT",
        "E_MODEL_INVALID",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "E_KERNEL_MISMATCH",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_PROFILE_INVALID",
        "W_ESTIMATE",
    ],
    keywords=["CNC profile milling", "contour milling", "cutter offset", "tool centerline"],
    findings=["CAM_UNCUT"],
    validated_by=[
        "tests/ops/cam/test_mill.py::test_contour",
        "tests/ops/cam/test_mill.py::test_a_slot_narrower_than_the_cutter_is_reported",
        "tests/ops/cam/test_mill.py::test_bad_tool",
    ],
    accepts=("mesh", "brep"),
)
def contour(
    ctx: Ctx,
    model: SolidIn,
    tool: ProfileRef,
    depth_mm: PosLength,
    side: Literal["outside", "inside"] = "outside",
    feed_mm_s: Speed | None = None,
    plunge_mm_s: Speed | None = None,
    spindle_rpm: Rpm | None = None,
    clearance_mm: PosLength = 5.0,
    stepdown_mm: PosLength | None = None,
) -> Result:
    """Contour toolpath along the outline of a part, offset by the tool radius.

    Args:
        model: the part.
        tool: tool profile (tool:<id>: d_mm, type).
        depth_mm: cutting depth from the top.
        side: outside cuts around the part, inside along its inner outline.
        feed_mm_s: cutting feed. Default preview 10 mm/s for milling or 1 mm/s for drilling.
        plunge_mm_s: axial entry rate. Defaults to one third of the feed.
        spindle_rpm: clockwise speed. None omits the spindle start.
        clearance_mm: transfer height above the stock top.
        stepdown_mm: maximum depth per level. Defaults to the full cut depth.

    Notes:
        Offsets the projected outer boundary. Inside cuts the inward offset of that outline. Internal holes are separate features. path_length_mm excludes approaches.
        uncut_area_mm2 counts rounded inner corners and all slots and gaps too narrow for the cutter. Only such places are a warning.
        Starts at the work origin and retracts along Z. Unspecified feeds are illustrative. With no spindle speed the path is a preview and produces W_ESTIMATE. Verify setup and entry conditions separately.
    """
    from cad_for_ai.lib.cam import mill

    return mill.contour(
        ctx, model, tool, depth_mm, side, feed_mm_s, plunge_mm_s, spindle_rpm, clearance_mm, stepdown_mm
    )


@op(
    "cam.drill",
    version="1.0.0",
    produces="toolpath",
    returns={
        "moves": Metric("count", "motion blocks"),
        "cut_length_mm": Metric("mm", "programmed feed path including plunges"),
        "rapid_length_mm": Metric("mm", "rapid travel distance"),
        "time_s": Metric("s", "time for feed moves only"),
        "preview": Metric("bool", "some feed or spindle settings are unspecified"),
        "safe_z_mm": Metric("mm", "rapid transfer height"),
        "holes": Metric("table", "drill centres, tip depths, through status and references", shape="table"),
        "tip_mm": Metric("mm", "conical point length"),
        "cycles": Metric("count", "drilling cycles", priority=0),
        "depth_mm": Metric("mm", "drill depth to the tip, through holes include the tip length"),
    },
    acceptance=[
        Case(
            params={
                "model": "fixture:drill_plate:n=4,d_mm=5,t_mm=10",
                "holes": "faces(type=cyl)",
                "tool": "tool:drill_5",
            },
            expect={"cycles": (4, 0.0), "depth_mm": (11.5021515475689, 1e-6)},
            derivation="4 x d5 through a 10 mm plate with a 118 deg drill: 10 + (d/2) / tan(59 deg)",
        )
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_TYPE",
        "E_PARAM_RANGE",
        "E_PARAM_CONFLICT",
        "E_MODEL_INVALID",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "E_KERNEL_MISMATCH",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_PROFILE_INVALID",
        "W_ESTIMATE",
    ],
    keywords=["CNC drill holes", "drill cycles", "drill press", "tip allowance"],
    validated_by=["tests/ops/cam/test_mill.py::test_drill", "tests/ops/cam/test_mill.py::test_bad_tool"],
    accepts=("mesh", "brep"),
)
def drill(
    ctx: Ctx,
    model: SolidIn,
    holes: FaceSel,
    tool: ProfileRef,
    feed_mm_s: Speed | None = None,
    spindle_rpm: Rpm | None = None,
    clearance_mm: PosLength = 5.0,
) -> Result:
    """Drilling cycles for holes, one per hole; through holes drilled past the exit by the tip.

    Args:
        model: the part.
        holes: the hole walls to drill.
        tool: drill profile (tool:<id>: d_mm, tip_angle_deg).
        feed_mm_s: cutting feed. Default preview 10 mm/s for milling or 1 mm/s for drilling.
        spindle_rpm: clockwise speed. None omits the spindle start.
        clearance_mm: transfer height above the stock top.

    Notes:
        Vertical bores open at the top. Through holes include the drill tip beyond the exit. Blind holes stop the tip at the end of the selected cylinder.
        Starts at the work origin and retracts along Z. Unspecified feeds are illustrative. With no spindle speed the path is a preview and produces W_ESTIMATE. Verify setup and entry conditions separately.
    """
    from cad_for_ai.lib.cam import mill

    return mill.drill(ctx, model, holes, tool, feed_mm_s, spindle_rpm, clearance_mm)


@op(
    "cam.post",
    version="1.0.0",
    returns={
        "cut_length_mm": Metric("mm", "programmed feed path including plunges"),
        "time_s": Metric("s", "time for feed moves only"),
        "lines": Metric("count", "lines written", priority=0),
        "bytes": Metric("count", "file size"),
        "moves": Metric("count", "motion blocks written"),
        "readback_max_error_mm": Metric("mm", "largest end-point difference after reading the file back"),
    },
    acceptance=[
        Case(
            params={"toolpath": "fixture:cnc_square", "controller": "grbl", "path": "square_grbl.nc"},
            expect={"moves": (3, 0.0), "readback_max_error_mm": (0.0, 0.001)},
            derivation="3 cutting moves posted and read back with the cam.read rules: end points within 0.001 mm",
        )
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_TYPE",
        "E_PARAM_RANGE",
        "E_PARAM_CONFLICT",
        "E_MODEL_INVALID",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "E_KERNEL_MISMATCH",
        "E_REF_NOT_FOUND",
        "E_PATH_OUTSIDE",
        "E_GCODE_PARSE",
        "W_ESTIMATE",
    ],
    keywords=["postprocess CNC", "NC export", "GRBL", "LinuxCNC", "Fanuc", "machining G-code"],
    validated_by=["tests/ops/cam/test_nc.py::test_post", "tests/ops/cam/test_nc.py::test_unsupported"],
    accepts=("toolpath",),
    cacheable=False,
)
def post(ctx: Ctx, toolpath: ToolpathIn, controller: Literal["grbl", "linuxcnc", "fanuc"], path: FileOut) -> Result:
    """Post-process a CNC toolpath into G-code for a controller.

    Args:
        toolpath: the CNC toolpath (process cnc).
        controller: the G-code dialect.
        path: the G-code file to write (workspace-relative).

    Notes:
        Returns files.out in the common linear and XY arc subset. Checks readback endpoints, feeds and modes before publishing the single-tool NC file. Review origin, speed, tools and clearances in a simulator.
        The path must start at the work origin, so turn and mirror it about the origin only. To shift a job, move the part before making the path or set the origin on the machine.
    """
    from cad_for_ai.lib.cam import nc

    return nc.post(ctx, ctx.load(toolpath, "toolpath"), controller, path)


@op(
    "cam.read",
    version="1.0.0",
    produces="toolpath",
    returns={
        "dialect": Metric("str", "requested or detected NC dialect, generic if unidentified"),
        "moves": Metric("count", "motion blocks", priority=0),
        "cut_length_mm": Metric("mm", "length of the cutting moves", priority=0),
        "rapid_length_mm": Metric("mm", "length of the rapid moves"),
        "time_s": Metric("s", "time at the programmed feeds (rapids excluded)"),
    },
    acceptance=[
        Case(
            params={"path": "cam_read_square.nc", "dialect": "auto"},
            expect={
                "moves": (2, 0.0),
                "cut_length_mm": (20.0, 1e-9),
                "rapid_length_mm": (0.0, 1e-9),
                "time_s": (2.0, 1e-9),
            },
            derivation="G1 X10 Y0 F600 then G1 X10 Y10 from the origin: 20 mm at 600 mm/min = 10 mm/s takes 2.0 s",
        )
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_TYPE",
        "E_PARAM_RANGE",
        "E_PARAM_CONFLICT",
        "E_MODEL_INVALID",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "E_KERNEL_MISMATCH",
        "E_REF_NOT_FOUND",
        "E_PATH_OUTSIDE",
        "E_GCODE_PARSE",
        "W_ESTIMATE",
    ],
    keywords=["parse NC file", "CNC G-code", "G2 G3", "read toolpath", "milling time", "rapid travel"],
    validated_by=["tests/ops/cam/test_nc.py::test_read", "tests/ops/cam/test_nc.py::test_unsupported"],
)
def read(ctx: Ctx, path: FileIn, dialect: Literal["auto", "grbl", "linuxcnc", "fanuc"] = "auto") -> Result:
    """Read CNC G-code into a toolpath with lengths and machining time.

    Args:
        path: the G-code file.
        dialect: the controller dialect; auto detects it.

    Notes:
        Reads local UTF-8 NC files with linear and XY arc moves, G20/G21, G90/G91 and units per minute. Time excludes rapid moves. Unknown motion codes and cycles produce line errors.
    """
    from cad_for_ai.lib.cam import nc

    return nc.read(ctx, path, dialect)
