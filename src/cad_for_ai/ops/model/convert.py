"""model.convert: tessellate a B-rep or rebuild a mesh as a B-rep, with the loss measured (sections 2.4, 8.5)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, ModelRef, PosLength


@op(
    "model.convert",
    version="1.0.0",
    produces="mesh",
    accepts=("brep", "mesh", "surface"),
    returns={
        "chord_tol_mm": Metric("mm", "chord tolerance used (scaled per 2.4; coarsened under max_tris)"),
        "volume_delta_pct": Metric("pct", "(converted - source volume) / source volume", priority=0),
        "max_dev_mm": Metric("mm", "largest sampled distance between source and converted surface", priority=0),
        "tris": Metric("count", "triangles of the mesh side"),
        "faces": Metric("count", "faces of the result (B-rep faces, or named mesh faces)"),
    },
    cost="slow",
    stability="stable",
    errors=("E_KERNEL_MISMATCH", "E_TOO_LARGE", "E_NOT_IMPLEMENTED"),
    keywords=("tessellate", "triangulate", "mesh to step", "brep to mesh", "faceted", "stl to step"),
    validated_by=(
        "tests/ops/model/test_convert.py::test_brep_sphere_to_mesh_keeps_volume_and_names",
        "tests/ops/model/test_convert.py::test_mesh_to_faceted_brep_and_back",
        "tests/ops/model/test_convert.py::test_noop_and_mismatch",
        "tests/ops/model/test_convert.py::test_primitives_on_curved_regions_is_not_implemented",
    ),
    examples=[
        Example(
            {"model": "fixture:cube", "to": "mesh"},
            expect={"volume_delta_pct": (0.0, 1e-9), "faces": (6, 0)},
        ),
        Example({"model": "fixture:sphere:kernel=brep", "to": "mesh", "tol_mm": 0.05}, expect={"faces": (1, 0)}),
    ],
)
def convert(
    ctx: Ctx,
    model: ModelRef,
    to: Literal["mesh", "brep"],
    tol_mm: PosLength | None = None,
    angle_deg: Angle | None = None,
    method: Literal["faceted", "primitives"] = "faceted",
) -> Result:
    """Tessellate a B-rep into a labelled mesh or rebuild a mesh as a B-rep, measuring the loss.

    Args:
        model: a brep, mesh or closed surface.
        to: mesh or brep.
        tol_mm: chord tolerance; default settings.tess_tol_mm.
        angle_deg: angular deflection; default settings.tess_angle_deg.
        method: mesh -> brep: faceted (exact to the mesh) or primitives (planes only so far: curved regions are
            E_NOT_IMPLEMENTED).

    Notes:
        brep -> mesh names every triangle after its B-rep face.
    """
    src = ctx.load(model)
    kind = src.kind
    settings = ctx.settings
    tol = float(tol_mm if tol_mm is not None else getattr(settings, "tess_tol_mm", 0.01))
    angle = float(angle_deg if angle_deg is not None else getattr(settings, "tess_angle_deg", 2.0))
    if kind not in ("brep", "mesh", "surface"):
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"model.convert turns breps into meshes and meshes into breps; got a {kind}",
            "extrude 2D models (mesh.extrude, part.extrude); convert assembly parts one by one",
            param="model",
        )
    from cad_for_ai.kernel import convert as kc

    if to == "mesh":
        if kind == "brep":
            ctx.require("brep")
            mesh = kc.to_mesh(src, tol_mm=tol, angle_deg=angle, max_tris=int(settings.max_tris), ctx=ctx)
            ctx.progress(0.6, "tessellated")
            report = kc.deviation_report(src, mesh)
            chord = report["chord_tol_mm"] if report["chord_tol_mm"] is not None else kc.chord_tolerance(src, tol)
            data = {
                "chord_tol_mm": chord,
                "volume_delta_pct": report["volume_delta_pct"],
                "max_dev_mm": report["max_dev_mm"],
            }
            accuracy = {"abs_mm": float(chord)}
            method_used = "tess"
        else:
            mesh = src if kind == "mesh" else kc.to_mesh(src, tol_mm=tol, angle_deg=angle)
            data = {"volume_delta_pct": 0.0, "max_dev_mm": 0.0}
            accuracy = {"rel": 1e-9}
            method_used = "exact_mesh"
        data.update(tris=mesh.tris(), faces=len(mesh.names.names()))  # type: ignore[attr-defined]
        exact = ctx.replaced(src) if kind == "brep" else None
        note = f"the exact part is {exact}" if exact else None
        return Result(data=data, models={"out": mesh}, method=method_used, accuracy=accuracy, note=note)
    # to == "brep"
    if kind == "brep":
        return Result(
            data={"volume_delta_pct": 0.0, "max_dev_mm": 0.0, "faces": len(src.faces())},  # type: ignore[attr-defined]
            models={"out": src},
            method="exact_brep",
            accuracy={"rel": 1e-9},
        )
    ctx.require("brep")
    mesh = src if kind == "mesh" else kc.to_mesh(src, tol_mm=tol, angle_deg=angle)
    brep = kc.to_brep(mesh, method=method, ctx=ctx)  # type: ignore[arg-type]
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(brep.solid(), props)
    v_mesh = mesh.volume_mm3()  # type: ignore[attr-defined]
    delta = (float(props.Mass()) - v_mesh) / v_mesh * 100.0 if v_mesh else 0.0
    return Result(
        data={
            "volume_delta_pct": delta,
            "max_dev_mm": 0.0,
            "tris": mesh.tris(),  # type: ignore[attr-defined]
            "faces": len(brep.faces()),
        },
        models={"out": brep},
        method="exact_mesh",
        accuracy={"rel": 1e-9},
    )
