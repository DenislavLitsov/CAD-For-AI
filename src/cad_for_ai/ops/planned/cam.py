"""Reserved contracts of the cam namespace (section 2.1: CAM toolpaths) and the fixtures their cases use.

Each @interface is a typed signature with its returned metrics and one analytic acceptance case; calling it gives
E_NOT_IMPLEMENTED whose fix is the scaffold command `cadforai plugin new x.<you> --implements cam.<op>` plus any
provider of the plugin index. Fixtures: `drill_plate` (a plate with n through holes, t thick) and `cnc_square`
(a toolpath of three cutting moves around a square). Tool profiles are WP-check's (tool:endmill_6, tool:drill_5).

This module also imports cad_for_ai.plugins.index and .scaffold, so the manifest walk indexes what they register
(the plugin-index-1 schema and the code E_SCAFFOLD_EXISTS).
"""

from __future__ import annotations

import math
from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.extensions import fixture
from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import FaceSel, FileIn, FileOut, OneFace, PosLength, ProfileRef, SolidIn, ToolpathIn
from cad_for_ai.plugins import index as _index  # noqa: F401 - registers the plugin-index-1 schema
from cad_for_ai.plugins import scaffold as _scaffold  # noqa: F401 - registers E_SCAFFOLD_EXISTS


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


@interface(
    "cam.face",
    version="1.0.0",
    produces="toolpath",
    returns={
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
)
def face(ctx: Ctx, model: SolidIn, tool: ProfileRef, stepover_mm: PosLength, depth_mm: PosLength) -> Result:
    """Facing toolpath over the top face of a part: parallel passes at a stepover.

    Args:
        model: the part or stock whose top face is faced.
        tool: tool profile (tool:<id>: d_mm, type).
        stepover_mm: distance between neighbouring passes (at most the tool diameter).
        depth_mm: material removed from the top.

    Notes:
        Produces a toolpath model (header process cnc). Reserved contract: plugins implement it.
    """


@interface(
    "cam.pocket",
    version="1.0.0",
    produces="toolpath",
    returns={
        "removed_mm3": Metric("mm3", "material volume the pocket toolpath removes", priority=0),
        "min_wall_distance_mm": Metric("mm", "smallest distance from a tool centre to the pocket wall"),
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
)
def pocket(
    ctx: Ctx, model: SolidIn, face: OneFace, tool: ProfileRef, stepover_mm: PosLength, depth_mm: PosLength
) -> Result:
    """Pocket toolpath clearing the region of one face down to a depth.

    Args:
        model: the part.
        face: the face whose outline bounds the pocket (its region is cleared).
        tool: tool profile (tool:<id>: d_mm, type).
        stepover_mm: distance between neighbouring passes.
        depth_mm: pocket depth below the face.

    Notes:
        Inside corners keep the tool radius. Produces a toolpath model (process cnc). Reserved contract.
    """


@interface(
    "cam.contour",
    version="1.0.0",
    produces="toolpath",
    returns={"path_length_mm": Metric("mm", "length of the tool-centre path", priority=0)},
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
)
def contour(
    ctx: Ctx,
    model: SolidIn,
    tool: ProfileRef,
    depth_mm: PosLength,
    side: Literal["outside", "inside"] = "outside",
) -> Result:
    """Contour toolpath along the outline of a part, offset by the tool radius.

    Args:
        model: the part.
        tool: tool profile (tool:<id>: d_mm, type).
        depth_mm: cutting depth from the top.
        side: outside cuts around the part, inside along its inner outline.

    Notes:
        Produces a toolpath model (process cnc). Reserved contract.
    """


@interface(
    "cam.drill",
    version="1.0.0",
    produces="toolpath",
    returns={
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
)
def drill(ctx: Ctx, model: SolidIn, holes: FaceSel, tool: ProfileRef) -> Result:
    """Drilling cycles for holes, one per hole; through holes drilled past the exit by the tip.

    Args:
        model: the part.
        holes: the hole walls to drill.
        tool: drill profile (tool:<id>: d_mm, tip_angle_deg).

    Notes:
        Produces a toolpath model (process cnc). Reserved contract.
    """


@interface(
    "cam.post",
    version="1.0.0",
    returns={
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
)
def post(ctx: Ctx, toolpath: ToolpathIn, controller: Literal["grbl", "linuxcnc", "fanuc"], path: FileOut) -> Result:
    """Post-process a CNC toolpath into G-code for a controller.

    Args:
        toolpath: the CNC toolpath (process cnc).
        controller: the G-code dialect.
        path: the G-code file to write (workspace-relative).

    Notes:
        Returns files.out. The provider reads its file back as cam.read would and reports the largest end-point
        difference (readback_max_error_mm). Reserved contract.
    """


@interface(
    "cam.read",
    version="1.0.0",
    produces="toolpath",
    returns={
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
)
def read(ctx: Ctx, path: FileIn, dialect: Literal["auto", "grbl", "linuxcnc", "fanuc"] = "auto") -> Result:
    """Read CNC G-code into a toolpath with lengths and machining time.

    Args:
        path: the G-code file.
        dialect: the controller dialect; auto detects it.

    Notes:
        Produces a toolpath model (process cnc). Reserved contract.
    """
