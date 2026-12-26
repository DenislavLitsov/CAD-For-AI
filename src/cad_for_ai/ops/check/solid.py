"""check.solid: is this a valid closed solid? Open and non-manifold edges, duplicate and degenerate triangles,
orientation, bodies, self-intersections and slivers of any triangles; B-rep validity through BRepCheck/BOPAlgo."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.core.types import SurfaceIn

if TYPE_CHECKING:
    from cad_for_ai.kernel.bodies import Bodies

register_finding("SOLID_OPEN_EDGES", unit="count", doc="edges used by one triangle only: the surface has holes")
register_finding("SOLID_NONMANIFOLD", unit="count", doc="edges shared by more than two triangles")
register_finding("SOLID_DUPLICATE", unit="count", doc="triangles repeating the vertices of an earlier triangle")
register_finding("SOLID_DEGENERATE", unit="count", doc="zero-area triangles (a repeated or collinear vertex)")
register_finding("SOLID_FLIPPED", unit="count", doc="edges whose two triangles disagree on orientation")
register_finding("SOLID_SELF_INTERSECTION", unit="count", doc="pairs of triangles that cross each other")
register_finding("SOLID_SLIVER", unit="mm2", doc="a region thinner than 0.01 mm, e.g. the skin of a coplanar cut")
register_finding("SOLID_INSIDE_OUT", unit="count", doc="a closed body whose normals point inward (size: triangles)")
register_finding(
    "SOLID_OVERLAP",
    unit="mm3",
    doc="bodies that overlap, are there twice or lie in one another, cavities through the surface (size: what is shared)",
)
# The codes SOLID_BREP_* are registered by kernel.brep (check()).

_HINTS = {
    "SOLID_OPEN_EDGES": ("open", "fail", "close the holes: mesh.repair"),
    "SOLID_NONMANIFOLD": ("nonmanifold", "fail", "edge shared by 3+ triangles: mesh.repair or separate the bodies"),
    "SOLID_DUPLICATE": ("duplicate", "fail", "duplicate triangles: mesh.repair removes them"),
    "SOLID_DEGENERATE": ("degenerate", "warn", "zero-area triangles: mesh.repair removes them"),
    "SOLID_FLIPPED": ("flipped", "fail", "inconsistent normals: mesh.repair orients them"),
}
# what kernel.bodies finds -> (code, the reason in the summary: one body, several, hint)
_BODIES = {
    "inside_out": ("SOLID_INSIDE_OUT", "a body inside out", "{} bodies inside out", "mesh.repair turns it round"),
    "copy": ("SOLID_OVERLAP", "a body twice", "{} copies of bodies", "the same body again: mesh.repair keeps one"),
    "overlap": ("SOLID_OVERLAP", "", "{} bodies overlap", "bodies overlap here: mesh.repair unites them"),
    "buried": (
        "SOLID_OVERLAP",
        "a body in the material of another",
        "{} bodies in the material of others",
        "adds nothing: mesh.repair removes it (a cavity would have to face inwards)",
    ),
    "inlay": (
        "SOLID_OVERLAP",
        "a body of another colour in the material of another",
        "{} bodies of another colour in the material of others",
        "it lies in the body around it: mesh.repair cuts its place out there",
    ),
    "cavities": ("SOLID_OVERLAP", "", "{} cavities overlap", "cavities overlap here: mesh.repair unites them"),
    "open": (
        "SOLID_OVERLAP",
        "a cavity through the surface",
        "{} cavities through the surface",
        "a cavity breaks through the surface of its body: mesh.repair cuts it open",
    ),
    "void": (
        "SOLID_OVERLAP",
        "a cavity in a cavity",
        "{} cavities in cavities",
        "adds nothing: mesh.repair removes it",
    ),
    "flat": (
        "SOLID_SLIVER",
        "a body without thickness",
        "{} bodies without thickness",
        "encloses nothing: remove it",
    ),
    "unsure": (
        "SOLID_OVERLAP",
        "a body that could not be judged",
        "{} bodies that could not be judged",
        "how it lies to the bodies beside it could not be calculated: check it alone, or try mesh.repair",
    ),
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
        "bodies": Metric("count", "separate pieces of material (B-rep: solids)", priority=0),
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
        "SOLID_OVERLAP",
        "SOLID_BREP_INVALID",
        "SOLID_BREP_INSIDE_OUT",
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
        "tests/ops/check/test_solid.py::test_every_body_is_judged",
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
        model: the triangles to check (surface, mesh, file) or a B-rep (BRepCheck and BOPAlgo, plus its tessellation
            for slivers).

    Notes:
        Every body has to face outwards and to keep clear of the others: one that is inside out, there twice, overlaps
        another or lies in its material is invalid (SOLID_INSIDE_OUT, SOLID_OVERLAP). Bodies that only touch, real
        cavities and loose bodies in them are fine. Nothing is repaired, and a file is judged as it is written:
        mesh.repair and io.read put the bodies right.
        Vertices are welded by exact position. Duplicate triangles stay in the edge counts, so a duplicated face
        also makes its edges non-manifold. Slivers are regions thinner than 0.01 mm (inward rays from every
        triangle), for closed meshes only. Degenerate triangles warn; they do not make it invalid.
    """
    from cad_for_ai.kernel import bodies
    from cad_for_ai.lib.formats.meshfmt import as_written
    from cad_for_ai.lib.printcheck import solid as lib
    from cad_for_ai.lib.printcheck.cluster import cluster_spots, findings_from, summary_line

    m = as_written(ctx, model)
    told = any(w["code"] == "W_BODIES_FAULTY" for w in ctx.warnings)  # about the bodies of a file
    kind = getattr(m, "kind", None)
    if kind == "brep":
        return _brep(ctx, m)
    mesh = m
    if kind == "surface":
        try:
            mesh = m.to_mesh(as_stored=True)
        except CadError:
            mesh = None
    elif kind != "mesh":
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"check.solid needs triangles or a B-rep, not a {kind} model",
            "pass a mesh, surface or B-rep model",
            param="model",
        )
    ctx.progress(0.1, "edges")
    found: Bodies | None = None
    sliver_count: int | None = None
    sliver_spots: list[Any] = []
    if mesh is None:
        stats = lib.triangle_stats(m.verts, m.tris)
        ctx.progress(0.3, "self-intersections")
        crossings, cross_spots, complete = lib.self_intersections(m.verts, m.tris, keep=stats["good"])
    else:
        verts, tris, _ = mesh.arrays()
        stats = lib.triangle_stats(verts, tris, bodies.shells(tris, len(verts)))
        found = bodies.judge_model(mesh, ctx=ctx)
        stats["bodies"] = found.pieces
        ctx.progress(0.3, "self-intersections")
        crossings, cross_spots = lib.edge_crossings(mesh)
        ctx.progress(0.7, "slivers")
        sliver_count, sliver_spots, complete = lib.slivers(mesh)
        overlap = any(f.kind not in ("inside_out", "flat") for f in found.faults)
        pieces = bodies.each(mesh.manifold, found) if crossings or sliver_count else []
        if len(pieces) > 1:  # bodies that touch neither cross nor leave a thin wall: what is left when each is alone?
            if not overlap:
                crossings, cross_spots = 0, []
            sliver_count, sliver_spots = 0, []
            for piece in map(mesh._derived, pieces):
                ctx.check_cancel()
                if not overlap:
                    count, spots = lib.edge_crossings(piece)
                    crossings, cross_spots = crossings + count, cross_spots + spots
                share = max(1000, lib.MAX_RAYS * piece.tris() // mesh.tris())
                count, spots, sampled_all = lib.slivers(piece, max_rays=share)
                sliver_count, sliver_spots = sliver_count + count, sliver_spots + spots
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
    findings += _body_findings(found, namer)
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
    faults = _body_faults(found)
    if told and not faults:  # a negative part that was cut out has united them already
        faults = ["faulty bodies in the file"]
    valid = bool(
        watertight and manifold and not faults and crossings == 0 and (sliver_count == 0) and stats["bodies"] >= 1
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
    why = _why_invalid(data, faults, sliver_count is None and watertight)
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


def _body_faults(found: Bodies | None) -> list[str]:
    """What is wrong with the bodies, for the summary."""
    out = []
    for kind, (_, one, many, _) in _BODIES.items():
        n = sum(len(f.volumes_mm3) for f in (found.faults if found is not None else ()) if f.kind == kind)
        if n:
            out.append(one if n == 1 and one else many.format(n))
    return out


def _body_findings(found: Bodies | None, namer: Any) -> list[Finding]:
    """One finding per body that is wrong, or per group that overlaps, at its place."""
    from cad_for_ai.lib.printcheck.cluster import Spot, cluster_spots, findings_from

    out: list[Finding] = []
    for fault in found.faults if found is not None else ():
        code, _, _, hint = _BODIES[fault.kind]
        volume = sum(fault.volumes_mm3) if fault.common_mm3 is None else fault.common_mm3
        size, unit = (float(fault.tris), None) if code == "SOLID_INSIDE_OUT" else (volume, "mm3")
        places = cluster_spots([Spot(*fault.at_mm, size, value=volume)])
        out += findings_from(
            places,
            code,
            "fail",
            namer=namer,
            unit=unit,
            value=(lambda p: p.worst.value) if unit is None else None,
            hint=hint,
            z_mm=False,
        )
    return out[:40]


def _why_invalid(data: dict[str, Any], faults: list[str], unchecked: bool) -> str | None:
    reasons = [
        *faults,
        "no body" if data["bodies"] < 1 and not faults else None,
        "open" if data["open_edges"] else None,
        "non-manifold" if data["nonmanifold_edges"] else None,
        "duplicates" if data["duplicate_tris"] else None,
        "not oriented" if not data["manifold"] and not data["nonmanifold_edges"] else None,
        "self-intersecting" if data["self_intersections"] else None,
        "slivers" if data["slivers"] else None,
        "not a closed mesh (slivers unchecked)" if unchecked and not faults else None,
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
    inward = sum(1 for f in findings if f.code == "SOLID_BREP_INSIDE_OUT")
    watertight = topo["open_edges"] == 0 and topo["nonmanifold_edges"] == 0 and topo["faces"] > 0
    manifold = topo["nonmanifold_edges"] == 0
    bodies = topo["solids"]
    faulty = invalid or inward or crossings or sliver_count
    data = {
        "valid": bool(watertight and manifold and not faulty and bodies >= 1),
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
    faults = [f"{invalid} invalid B-rep sub-shapes"] if invalid else []
    faults += [] if not inward else ["a body inside out" if inward == 1 else f"{inward} bodies inside out"]
    if watertight and bodies < 1:
        faults.append("a closed skin, not a solid: part.heal makes one")
    why = faults[0] if invalid else _why_invalid(data, faults, False)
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
