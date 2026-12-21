"""Sheet-metal models (section 2.3, D20): a `brep` whose shape is build123d's zero-thickness reference Shell and
whose meta["sheet"] holds {"thickness_mm", "bend_radius_mm", "k_factor", "surface"} (the SheetParams fields).

BrepModel.solid() thickens the reference shell; only sheet.* ops and check.sheet read the shell itself, and they
reject plain solids with E_KERNEL_MISMATCH whose fix and retry point at sheet.from_solid. build123d is imported
inside the functions.
"""

from __future__ import annotations

import math
from typing import Any

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.brep import SheetParams, unwrap_shape

__all__ = ["allowance", "b3d_params", "sheet_shells", "thicken"]


def allowance(angle_deg: float, radius: float, thickness: float, k: float) -> float:
    """Neutral fibre arc length shared by unfolding and checking a reference shell."""
    return math.radians(abs(angle_deg)) * (radius + k * thickness)


def b3d_params(params: SheetParams) -> Any:
    """The build123d SheetMetalParameters(thickness, bend_radius, k_factor, sheet_surface) of `params`."""
    from build123d import SheetMetalParameters, SheetSurface

    surface = {
        "inside": SheetSurface.INSIDE,
        "outside": SheetSurface.OUTSIDE,
        "mid": SheetSurface.MID,
        "neutral": SheetSurface.NEUTRAL,
    }[params.surface]
    return SheetMetalParameters(
        params.thickness_mm,
        bend_radius=params.bend_radius_mm,
        k_factor=params.k_factor,
        sheet_surface=surface,
    )


def _as_shell(shape: Any) -> Any:
    """A build123d Shell of a reference shell given as a TopoDS_Shape, a build123d Shell/Face or a Compound of one
    shell."""
    from build123d import Face, Shell
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SHELL
    from OCP.TopExp import TopExp_Explorer

    if isinstance(shape, Shell):
        return shape
    if isinstance(shape, Face):
        return Shell([shape])
    topo = unwrap_shape(shape)
    if topo.ShapeType() == TopAbs_SHELL:
        return Shell(topo)
    shells = []
    ex = TopExp_Explorer(topo, TopAbs_SHELL)
    while ex.More():
        shells.append(ex.Current())
        ex.Next()
    if len(shells) == 1:
        return Shell(shells[0])
    faces = []
    ex = TopExp_Explorer(topo, TopAbs_FACE)
    while ex.More():
        faces.append(Face(ex.Current()))
        ex.Next()
    if not faces:
        raise CadError("E_KERNEL_MISMATCH", "a sheet model needs a reference shell with faces", "use sheet.base")
    return Shell(faces)


def thicken(shell: Any, params: SheetParams) -> Any:
    """The metal solid of a reference shell: build123d thicken(shell, sheet_parameters=...) as a TopoDS_Shape."""
    from build123d import thicken as b3d_thicken

    try:
        part = b3d_thicken(_as_shell(shell), sheet_parameters=b3d_params(params))
    except CadError:
        raise
    except Exception as exc:
        raise CadError(
            "E_GEOM_OP_FAILED",
            f"thickening the sheet by {params.thickness_mm:g} mm failed: {exc}",
            "check the reference shell and the bend radii (a radius below the thickness self-intersects)",
        ) from exc
    return unwrap_shape(part)


def sheet_shells(solid: Any, *, thickness_mm: float | None = None, tol_mm: float = 1e-4) -> tuple[Any, Any, float]:
    """build123d sheet_shells: the two sheet surfaces of a constant-thickness solid and its thickness, as
    (TopoDS_Shape, TopoDS_Shape, thickness_mm); E_GEOM_OP_FAILED when the thickness is not constant."""
    from build123d import Compound, Shape, Solid
    from build123d import sheet_shells as b3d_sheet_shells

    obj = solid
    if not isinstance(obj, (Solid, Compound)):
        cast = Shape.cast(unwrap_shape(solid))
        obj = cast if isinstance(cast, (Solid, Compound)) else Compound(cast.wrapped)
    if isinstance(obj, Compound) and len(obj.solids()) == 1:
        obj = obj.solids()[0]
    try:
        a, b, t = b3d_sheet_shells(obj, thickness=thickness_mm, tolerance=tol_mm)
    except Exception as exc:
        raise CadError(
            "E_GEOM_OP_FAILED",
            f"the solid is not a constant-thickness sheet: {exc}",
            "pass a solid of constant thickness (an extruded or thickened profile)",
        ) from exc
    return unwrap_shape(a), unwrap_shape(b), float(t)
