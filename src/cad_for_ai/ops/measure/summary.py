"""measure.summary: the first look at any model (section 8.9): kind, units, size, volume, area, topology, validity."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ModelRef


@op(
    "measure.summary",
    version="1.0.0",
    returns={
        "kind": Metric("enum", "model kind: mesh surface pointcloud brep sketch flat asm toolpath", priority=0),
        "units": Metric("str", "unit of every length (mm), with the units source when not native"),
        "bodies": Metric("count", "solids (assemblies: parts; sketches and flats: closed profiles)", priority=0),
        "volume_mm3": Metric("mm3", "enclosed volume of the solids", priority=0),
        "area_mm2": Metric("mm2", "surface area (sketches and flats: area of the closed profiles)"),
        "bbox_min_mm": Metric("mm", "axis-aligned bounding box, min corner", shape="vec3"),
        "bbox_max_mm": Metric("mm", "axis-aligned bounding box, max corner", shape="vec3"),
        "size_mm": Metric("mm", "bounding box size along x, y, z", shape="vec3", priority=0),
        "genus": Metric("count", "handles (through holes) of the surface"),
        "watertight": Metric("bool", "closed surface without open or non-manifold edges"),
        "valid": Metric("bool", "kernel validity: B-rep check, manifold, oriented surface, solvable sketch"),
        "faces": Metric("count", "named faces (B-rep faces, mesh label groups; sketches and flats: entities)"),
        "tris": Metric("count", "triangles (meshes and surfaces)"),
        "points": Metric("count", "vertices (meshes, surfaces), points (clouds), moves (toolpaths)"),
    },
    accepts=("mesh", "surface", "pointcloud", "brep", "sketch", "flat", "asm", "toolpath"),
    cost="fast",
    stability="stable",
    keywords=("inspect", "overview", "size", "dimensions", "first look", "volume", "watertight", "manifold"),
    validated_by=(
        "tests/ops/measure/test_summary.py::test_cube_mesh_summary",
        "tests/ops/measure/test_summary.py::test_bracket_brep_summary",
        "tests/ops/measure/test_summary.py::test_every_kind",
        "tests/ops/measure/test_summary.py::test_inside_out_brep_is_invalid",
    ),
    examples=[
        Example(
            {"model": "fixture:cube"},
            expect={"volume_mm3": (1000.0, 1e-6), "area_mm2": (600.0, 1e-6), "bodies": (1, 0), "genus": (0, 0)},
        ),
        Example({"model": "fixture:torus"}, expect={"genus": (1, 0)}),
    ],
)
def summary(ctx: Ctx, model: ModelRef) -> Result:
    """The first look at any model: kind, units, size, volume, area, bodies, genus and validity.

    Args:
        model: any model: mesh, surface, point cloud, B-rep (sheets through their solid), sketch, flat,
            assembly (parts at their home pose) or toolpath.

    Notes:
        Keys that do not apply to a kind are left out (a point cloud has no volume). B-reps are exact (BRepGProp),
        meshes polygon-exact; open surfaces report watertight false and no volume, inside-out B-rep solids valid
        false and no volume. A file whose bodies are inside out or overlap has the volume of its material and is not
        valid (W_BODIES_FAULTY). Models whose units were assumed on import warn W_UNITS_ASSUMED.
    """
    from cad_for_ai.lib.measure import topology

    m = ctx.load(model)
    data, method, accuracy = topology.summary_of(m)
    if any(w["code"] == "W_BODIES_FAULTY" for w in ctx.warnings):  # a file that is no valid solid until it is read
        data["valid"] = False
    topology.warn_units(ctx, m)
    parts = [data["kind"]]
    if "size_mm" in data:
        parts.append(" x ".join(topology.fmt("size_mm", v) for v in data["size_mm"]) + " mm")
    if "bodies" in data:
        n = int(data["bodies"])
        noun = {"asm": "part", "sketch": "profile", "flat": "profile"}.get(data["kind"], "body")
        plural = "bodies" if noun == "body" else noun + "s"
        parts.append(f"{n} {noun if n == 1 else plural}")
    if "volume_mm3" in data:
        parts.append(f"V {topology.fmt('volume_mm3', data['volume_mm3'], accuracy)} mm3")
    if "area_mm2" in data:
        parts.append(f"A {topology.fmt('area_mm2', data['area_mm2'], accuracy)} mm2")
    if data.get("genus"):
        parts.append(f"genus {data['genus']}")
    if data.get("watertight") is False:
        parts.append("open")
    if data.get("valid") is False:
        parts.append("invalid")
    if "points" in data and data["kind"] in ("pointcloud", "toolpath"):
        parts.append(f"{data['points']} {'points' if data['kind'] == 'pointcloud' else 'moves'}")
    return Result(data=data, method=method, accuracy=accuracy, summary=", ".join(parts))
