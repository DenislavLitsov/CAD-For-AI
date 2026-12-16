"""measure.topology: bodies, shells, faces, edges, vertices, Euler characteristic, genus, voids, open edges."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import SurfaceIn


@op(
    "measure.topology",
    version="1.0.0",
    returns={
        "bodies": Metric("count", "solids (surfaces: closed or open pieces)", priority=0),
        "shells": Metric("count", "connected surface pieces (outer skins and void walls)"),
        "faces": Metric("count", "named faces (B-rep faces; mesh and surface label groups)"),
        "edges": Metric("count", "B-rep edges (seams once); meshes and surfaces: triangle edges"),
        "vertices": Metric("count", "B-rep vertices; meshes and surfaces: welded triangle vertices"),
        "tris": Metric("count", "meshes and surfaces: triangles"),
        "euler": Metric("count", "Euler characteristic of the surface"),
        "genus": Metric("count", "handles (through holes) over all shells", priority=0),
        "voids": Metric("count", "closed cavities (shells beyond one per body)", priority=0),
        "open_edges": Metric("count", "edges with one adjacent face (holes in the surface)", priority=0),
        "nonmanifold_edges": Metric("count", "edges with three or more adjacent faces"),
        "face_types": Metric("count", "named faces per type (plane cyl cone sphere torus bspline other)", "map"),
    },
    accepts=("brep", "mesh", "surface"),
    cost="fast",
    stability="stable",
    keywords=("genus", "holes", "watertight", "manifold", "euler", "voids", "cavities", "open edges", "shells"),
    validated_by=(
        "tests/ops/measure/test_topology.py::test_torus_and_plate_genus",
        "tests/ops/measure/test_topology.py::test_hollow_sphere_void",
        "tests/ops/measure/test_topology.py::test_open_top_cube_surface",
        "tests/ops/measure/test_topology.py::test_brep_counts_and_face_types",
        "tests/ops/measure/test_topology.py::test_named_faces_and_exact_counts",
        "tests/ops/measure/test_topology.py::test_crosscheck_compares_no_representation_counts",
    ),
    examples=[
        Example({"model": "fixture:torus"}, expect={"genus": (1, 0), "bodies": (1, 0)}),
        Example({"model": "fixture:hollow_sphere"}, expect={"voids": (1, 0), "shells": (2, 0)}),
    ],
)
def topology(ctx: Ctx, model: SurfaceIn) -> Result:
    """Topology counts of a solid or surface: bodies, shells, genus, voids, open edges, faces.

    Args:
        model: a B-rep (sheets: their solid), a mesh or a surface (any triangles, open ones included).

    Notes:
        B-reps count their topology (Euler-Poincare V - E + 2F - wires); meshes and surfaces count triangles (tris),
        their edges and welded vertices (V - E + tris). genus = (2 shells - euler - boundary loops) / 2. Counts are
        exact; edges and vertices differ between a B-rep and its tessellation by nature.
    """
    from cad_for_ai.lib.measure import topology as topo

    m = ctx.load(model)
    topo.warn_units(ctx, m)
    # counts are exact (section 4.6: tol 0); edges and vertices are representation-specific, so a crosscheck must
    # not compare them against the tessellation's (abs_count 0 declares exactness and no band)
    accuracy = {"abs_count": 0.0}
    tris = None
    if m.kind == "brep":
        stats = topo.brep_topology(m.solid())
        types = topo.face_type_counts(m)
        method = "exact_brep"
    elif m.kind == "mesh":
        stats = topo.mesh_topology(m)
        types = topo.face_type_counts(m)
        method = "exact_mesh"
        tris, stats = stats["faces"], {**stats, "faces": len(m.label_groups())}
    elif m.kind == "surface":
        stats = topo.surface_topology(m)
        types = {}
        method = "exact_mesh"
        tris = stats["faces"]
        stats = {**stats, "faces": len({int(x) for x in m.labels.tolist()})}
    else:
        from cad_for_ai.core.errors import CadError

        raise CadError(
            "E_KERNEL_MISMATCH",
            f"a {m.kind} model has no surface topology",
            "pass a B-rep, mesh or surface; measure.summary reads every kind",
            param="model",
        )
    keys = ("bodies", "shells", "faces", "edges", "vertices", "euler", "genus", "voids")
    data: dict[str, object] = {k: int(stats[k]) for k in keys}
    if tris is not None:
        data["tris"] = int(tris)
    data["open_edges"] = int(stats["open_edges"])
    data["nonmanifold_edges"] = int(stats["nonmanifold_edges"])
    if types:
        data["face_types"] = types
    return Result(data=data, method=method, accuracy=accuracy, summary=topo.counts_summary(stats))
