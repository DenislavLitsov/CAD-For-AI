"""check.solid: is this a valid closed solid? Open and non-manifold edges, duplicate and degenerate triangles,
orientation, bodies, self-intersections and slivers of any triangles; B-rep validity through BRepCheck/BOPAlgo."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.core.types import SurfaceIn

register_finding("SOLID_OPEN_EDGES", unit="count", doc="edges used by one triangle only: the surface has holes")
register_finding("SOLID_NONMANIFOLD", unit="count", doc="edges shared by more than two triangles")
register_finding("SOLID_DUPLICATE", unit="count", doc="triangles repeating the vertices of an earlier triangle")
register_finding("SOLID_DEGENERATE", unit="count", doc="zero-area triangles (a repeated or collinear vertex)")
register_finding("SOLID_FLIPPED", unit="count", doc="edges whose two triangles disagree on orientation")
register_finding("SOLID_SELF_INTERSECTION", unit="count", doc="pairs of triangles that cross each other")
register_finding("SOLID_SLIVER", unit="mm2", doc="a region thinner than 0.01 mm, e.g. the skin of a coplanar cut")
register_finding("SOLID_INSIDE_OUT", unit="count", doc="a closed surface whose normals point inward (size: triangles)")
# SOLID_BREP_INVALID, SOLID_BREP_SELF_INTERSECTION and SOLID_BREP_SMALL_EDGE are registered by kernel.brep (check()).

_HINTS = {
    "SOLID_OPEN_EDGES": ("open", "fail", "close the holes: mesh.repair"),
    "SOLID_NONMANIFOLD": ("nonmanifold", "fail", "edge shared by 3+ triangles: mesh.repair or separate the bodies"),
    "SOLID_DUPLICATE": ("duplicate", "fail", "duplicate triangles: mesh.repair removes them"),
    "SOLID_DEGENERATE": ("degenerate", "warn", "zero-area triangles: mesh.repair removes them"),
    "SOLID_FLIPPED": ("flipped", "fail", "inconsistent normals: mesh.repair orients them"),
    "SOLID_INSIDE_OUT": ("inside_out", "fail", "normals point inward (negative volume): mesh.repair flips them"),
}


@op(
    "check.solid",
    version="1.0.0",
    returns={
        "valid": Metric(
            "bool", "closed, manifold, oriented outward, a body, no duplicates, crossings or slivers", priority=0
        ),
        "watertight": Metric("bool", "no open or non-manifold edges and no duplicate triangles", priority=0),
        "manifold": Metric("bool", "every edge has at most two consistently oriented triangles"),
        "bodies": Metric("count", "connected bodies (B-rep: solids)", priority=0),
        "open_edges": Metric("count", "edges used by one triangle (B-rep: free edges)"),
        "nonmanifold_edges": Metric("count", "edges used by more than two triangles or faces"),
        "duplicate_tris": Metric("count", "triangles repeating an earlier triangle's vertices"),
        "degenerate_tris": Metric("count", "zero-area triangles"),
        "slivers": Metric("count", "regions thinner than 0.01 mm (null for open surfaces)"),
        "self_intersections": Metric("count", "crossing triangle pairs (B-rep: self-intersecting faces)"),
    },
    accepts=("surface", "mesh", "brep"),
    cost="slow",
    stability="stable",
    findings=(
        "SOLID_OPEN_EDGES",
        "SOLID_NONMANIFOLD",
        "SOLID_DUPLICATE",
        "SOLID_DEGENERATE",
        "SOLID_FLIPPED",
        "SOLID_SELF_INTERSECTION",
        "SOLID_SLIVER",
        "SOLID_INSIDE_OUT",
        "SOLID_BREP_INVALID",
        "SOLID_BREP_SELF_INTERSECTION",
        "SOLID_BREP_SMALL_EDGE",
    ),
    keywords=("validity", "watertight", "manifold", "holes", "self intersection", "sliver", "repair", "printable"),
    validated_by=(
        "tests/ops/check/test_solid.py::test_clean_cube_passes",
        "tests/ops/check/test_solid.py::test_duplicated_face_is_counted_and_nonmanifold",
        "tests/ops/check/test_solid.py::test_coplanar_cut_sliver_is_found",
        "tests/ops/check/test_solid.py::test_open_surface_counts_its_hole",
        "tests/ops/check/test_solid.py::test_crossing_bodies_self_intersect",
        "tests/ops/check/test_solid.py::test_invalid_input_never_passes",
    ),
    examples=[
        Example({"model": "fixture:cube"}, expect={"open_edges": (0, 0), "bodies": (1, 0), "slivers": (0, 0)}),
        Example({"model": "fixture:two_boxes"}, expect={"bodies": (2, 0)}),
    ],
)
def solid(ctx: Ctx, model: SurfaceIn) -> Result:
    """Is it a valid solid? Holes, non-manifold edges, duplicates, crossings and slivers.

    Args:
        model: the triangles to check (surface, mesh) or a B-rep (BRepCheck and BOPAlgo, plus its tessellation for
            slivers).

    Notes:
        Vertices are welded by exact position. Duplicate triangles stay in the edge counts, so a duplicated face
        also makes its edges non-manifold. Slivers are regions thinner than 0.01 mm (inward rays from every
        triangle), for closed meshes only. Degenerate triangles warn; they do not make it invalid.
    """
    from cad_for_ai.lib.printcheck import solid as lib
    from cad_for_ai.lib.printcheck.cluster import cluster_spots, findings_from, summary_line

    m = ctx.load(model)
    kind = getattr(m, "kind", None)
    if kind == "brep":
        return _brep(ctx, m)
    if kind == "mesh":
        verts, tris, _ = m.arrays()
        mesh = m
    elif kind == "surface":
        verts, tris = m.verts, m.tris
        try:
            mesh = m.to_mesh()
        except CadError:
            mesh = None
    else:
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"check.solid needs triangles or a B-rep, not a {kind} model",
            "pass a mesh, surface or B-rep model",
            param="model",
        )
    ctx.progress(0.1, "edges")
    stats = lib.triangle_stats(verts, tris)
    ctx.progress(0.3, "self-intersections")
    if mesh is not None:
        crossings, cross_spots = lib.edge_crossings(mesh)
        complete = True
    else:
        crossings, cross_spots, complete = lib.self_intersections(verts, tris, keep=stats["good"])
    ctx.progress(0.7, "slivers")
    sliver_count: int | None = None
    sliver_spots: list[Any] = []
    if mesh is not None:
        sliver_count, sliver_spots, sampled_all = lib.slivers(mesh)
        complete = complete and sampled_all
    if not complete:
        ctx.warn("W_ESTIMATE", "check.solid sampled a very large mesh: counts of crossings or slivers are lower bounds")
    namer = None
    if mesh is not None:
        from cad_for_ai.lib.printcheck.cluster import LabelNamer

        namer = LabelNamer(mesh)
    findings: list[Finding] = []
    for code, (key, sev, hint) in _HINTS.items():
        findings += findings_from(cluster_spots(stats["spots"][key]), code, sev, namer=namer, hint=hint, z_mm=False)
    findings += findings_from(
        cluster_spots(cross_spots),
        "SOLID_SELF_INTERSECTION",
        "fail",
        namer=namer,
        hint="self-intersecting: mesh.repair, or rebuild the boolean that made it",
        z_mm=False,
    )
    findings += findings_from(
        cluster_spots(sliver_spots),
        "SOLID_SLIVER",
        "fail",
        namer=namer,
        unit="mm2",
        value=lambda p: min(s.value for s in p.spots if s.value is not None),
        hint="paper-thin region: move the cutter off the coplanar face, or mesh.repair",
        z_mm=False,
    )
    watertight = bool(stats["watertight"])
    manifold = bool(stats["nonmanifold_edges"] == 0 and stats["oriented"])
    valid = bool(
        watertight
        and manifold
        and not stats["inside_out"]
        and crossings == 0
        and (sliver_count == 0)
        and stats["bodies"] >= 1
    )
    data = {
        "valid": valid,
        "watertight": watertight,
        "manifold": manifold,
        "bodies": int(stats["bodies"]),
        "open_edges": int(stats["open_edges"]),
        "nonmanifold_edges": int(stats["nonmanifold_edges"]),
        "duplicate_tris": int(stats["duplicate_tris"]),
        "degenerate_tris": int(stats["degenerate_tris"]),
        "slivers": sliver_count,
        "self_intersections": int(crossings),
    }
    why = _why_invalid(data, stats["inside_out"], sliver_count is None and watertight)
    checks = _checks(data, stats["flipped_edges"], why)
    accuracy = {"rel": 1e-9, "abs_mm": lib.SLIVER_MM}
    return Result(
        data=data,
        checks=checks,
        findings=findings,
        method="exact_mesh",
        accuracy=accuracy,
        summary=summary_line(checks, findings, accuracy, _parts(data, why)),
    )


def _why_invalid(data: dict[str, Any], inside_out: bool, unchecked: bool) -> str | None:
    reasons = [
        "no body" if data["bodies"] < 1 else None,
        "open" if data["open_edges"] else None,
        "non-manifold" if data["nonmanifold_edges"] else None,
        "duplicates" if data["duplicate_tris"] else None,
        "not oriented" if not data["manifold"] and not data["nonmanifold_edges"] else None,
        "inside out" if inside_out else None,
        "self-intersecting" if data["self_intersections"] else None,
        "slivers" if data["slivers"] else None,
        "not a closed mesh (slivers unchecked)" if unchecked and not inside_out else None,
    ]
    found = [r for r in reasons if r]
    return ", ".join(found) if found else None


def _parts(data: dict[str, Any], why: str | None) -> list[str]:
    parts = [f"bodies {data['bodies']}", f"invalid: {why}" if why else "valid"]
    for key in ("open_edges", "nonmanifold_edges", "duplicate_tris", "self_intersections", "slivers"):
        if data.get(key):
            parts.append(f"{key.replace('_', ' ')} {data[key]}")
    return parts


def _checks(data: dict[str, Any], flipped: int, why: str | None) -> list[Check]:
    out = [
        Check("solid.valid", data["valid"], True, "==", why=why or "a closed, oriented solid"),
        Check("solid.bodies", data["bodies"], 1, ">=", why="a solid encloses at least one body"),
        Check("solid.open_edges", data["open_edges"], 0, "<=", why="holes in the surface"),
        Check("solid.nonmanifold_edges", data["nonmanifold_edges"], 0, "<=", why="edges shared by 3+ triangles"),
        Check("solid.duplicate_tris", data["duplicate_tris"], 0, "<="),
        Check("solid.self_intersections", data["self_intersections"], 0, "<="),
        Check("solid.degenerate_tris", data["degenerate_tris"], 0, "<=", sev="warn"),
    ]
    if data["slivers"] is not None:
        out.insert(6, Check("solid.slivers", data["slivers"], 0, "<=", why="regions thinner than 0.01 mm"))
    if flipped:
        out.append(Check("solid.manifold", data["manifold"], True, "==", why=f"{flipped} edges with flipped triangles"))
    return out


def _brep(ctx: Ctx, m: Any) -> Result:
    from cad_for_ai.lib.printcheck import solid as lib
    from cad_for_ai.lib.printcheck.cluster import cluster_spots, findings_from, summary_line

    findings: list[Finding] = list(m.check())
    shape = m.solid() if getattr(m, "sheet", None) is not None else m.shape
    topo = lib.brep_topology(shape)
    sliver_count: int | None = None
    sliver_spots: list[Any] = []
    namer = None
    try:
        mesh = ctx.load(m, "mesh")
    except CadError:
        mesh = None
    if mesh is not None:
        from cad_for_ai.lib.printcheck.cluster import LabelNamer

        sliver_count, sliver_spots, _ = lib.slivers(mesh)
        namer = LabelNamer(mesh)
        findings += findings_from(
            cluster_spots(sliver_spots),
            "SOLID_SLIVER",
            "fail",
            namer=namer,
            unit="mm2",
            value=lambda p: min(s.value for s in p.spots if s.value is not None),
            hint="paper-thin region: move the cutter off the coplanar face",
            z_mm=False,
        )
    crossings = sum(1 for f in findings if f.code == "SOLID_BREP_SELF_INTERSECTION")
    invalid = sum(1 for f in findings if f.code in ("SOLID_BREP_INVALID", "SOLID_BREP_SMALL_EDGE"))
    watertight = topo["open_edges"] == 0 and topo["nonmanifold_edges"] == 0 and topo["faces"] > 0
    manifold = topo["nonmanifold_edges"] == 0
    bodies = topo["solids"] if topo["solids"] else topo["shells"]
    data = {
        "valid": bool(watertight and manifold and invalid == 0 and crossings == 0 and not sliver_count and bodies >= 1),
        "watertight": bool(watertight),
        "manifold": bool(manifold),
        "bodies": int(bodies),
        "open_edges": int(topo["open_edges"]),
        "nonmanifold_edges": int(topo["nonmanifold_edges"]),
        "duplicate_tris": 0,
        "degenerate_tris": 0,
        "slivers": sliver_count,
        "self_intersections": int(crossings),
    }
    why = f"{invalid} invalid B-rep sub-shapes" if invalid else _why_invalid(data, False, False)
    checks = _checks(data, 0, why)
    accuracy = {"rel": 1e-9}
    return Result(
        data=data,
        checks=checks,
        findings=findings,
        method="exact_brep",
        accuracy=accuracy,
        summary=summary_line(checks, findings, accuracy, _parts(data, why)),
    )
