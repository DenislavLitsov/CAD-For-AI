"""print.zones: solid-print modifier zones from solid_zone intents, tags or check.fdm sparse cores (section 8.6)."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_error
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ModelRef, NonNegLength, PosLength, ProfileRef

if TYPE_CHECKING:
    import numpy as np

register_error(
    "W_PRINT_NO_ZONES",
    exit=0,
    fix="add a solid_zone intent (model.intent kind=solid_zone), or pass source=tags with tags, or source=auto",
    doc="print.zones found nothing to make a zone of",
)

COLS = ["name", "role", "direction_deg", "volume_mm3"]
_WORD = re.compile(r"[^a-z0-9_]+")
_RESOLVED = "zone models are slicer modifier meshes; the model keeps its intents and tags"


@op(
    "print.zones",
    version="1.0.0",
    produces="mesh",
    accepts=("mesh", "brep"),
    returns={
        "zones": Metric("table", "per zone: name role direction_deg volume_mm3", shape="table", priority=0),
    },
    cost="slow",
    stability="stable",
    errors=("E_PARAM_MISSING", "E_PARAM_CONFLICT", "E_GEOM_EMPTY"),
    keywords=("solid infill", "modifier", "print solid", "hollow neck", "sparse core", "load path", "slicer zone"),
    validated_by=(
        "tests/ops/print/test_zones.py::test_intent_zone_on_the_neck",
        "tests/ops/print/test_zones.py::test_auto_zone_from_a_sparse_core_finding",
        "tests/ops/print/test_zones.py::test_tag_zones_and_groups",
        "tests/ops/print/test_zones.py::test_nothing_to_zone",
        "tests/ops/print/test_zones.py::test_tags_need_source_tags",
    ),
    examples=[
        Example(
            {"model": "fixture:neck", "source": "tags", "tags": ["neck.wall"], "reach_mm": 2, "grow_mm": 0},
            expect={"zones[0].volume_mm3": (706.727, 0.01)},
            note="the neck (r 2.8, z 4..10) grown 2 mm into base and head: z 1.859 .. 12.141 (2 / 0.934 on the axes)",
        )
    ],
)
def zones(
    ctx: Ctx,
    model: ModelRef,
    source: Literal["intents", "tags", "auto"] = "intents",
    tags: list[str] = [],  # noqa: B006 - the 8.6 signature; never mutated
    grow_mm: NonNegLength = 0.15,
    reach_mm: PosLength = 4.0,
    printer: ProfileRef = "printer:fdm_generic_0.4",
) -> Result:
    """Solid-print zones for the slicer: from solid_zone intents, tags or check.fdm sparse cores.

    Args:
        model: the part (a B-rep is tessellated).
        source: intents (solid_zone), tags (tags=) or auto (check.fdm sparse cores).
        tags: tag names or face selectors (with source=tags).
        grow_mm: growth of each zone beyond its region.
        reach_mm: growth all round beyond grow_mm (an intent's own wins).
        printer: for check.fdm and the layers (source=auto).

    Notes:
        A zone = hull of its region per face group grown reach_mm + grow_mm all round (gcode.coverage measures
        the material within reach_mm); auto zones grow the flagged neck's layers. direction_deg: infill angle.
    """
    import numpy as np

    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.lib.pip import zones as lib

    if tags and source != "tags":
        raise CadError(
            "E_PARAM_CONFLICT",
            f"tags are read only with source=tags (source is {source})",
            "pass source=tags with the tags, or drop tags",
            param="source",
            retry={"source": "tags"},
        )
    mesh = ctx.load(model, "mesh")
    specs: list[dict[str, Any]] = []
    if source == "intents":
        specs = _intent_specs(ctx, mesh, float(reach_mm))
        if not specs:
            ctx.warn("W_PRINT_NO_ZONES", "the model has no solid_zone intents")
    elif source == "tags":
        if not tags:
            raise CadError(
                "E_PARAM_MISSING",
                "source=tags needs tags",
                "pass tags=[<tag or face selector>, ...]",
                param="tags",
            )
        own = [ctx.selector(t, mesh) for t in tags]  # the zone is called after the face, however its part was named
        specs = [{"name": _word(t), "targets": [t], "direction": None, "reach": float(reach_mm)} for t in own]
    else:
        specs = _auto_specs(ctx, model, mesh, printer, float(reach_mm))
        if not specs:
            ctx.warn("W_PRINT_NO_ZONES", "check.fdm found no sparse core (FDM_SPARSE_CORE)")
    verts, tris, labels = mesh.arrays()  # type: ignore[attr-defined]
    rows: list[list[Any]] = []
    models: dict[str, Any] = {}
    taken: set[str] = set()
    for i, spec in enumerate(specs):
        ctx.progress(i / max(1, len(specs)), f"zone {i + 1}/{len(specs)}")
        face_ids: list[int] = []
        if "points" in spec:
            groups = [spec["points"]]
        else:
            groups = []
            for target in spec["targets"]:
                got, ids = _target_groups(
                    ctx, mesh, target, verts, tris, labels, "tags" if source == "tags" else "model"
                )
                groups += got
                face_ids += ids
        if not groups or all(len(g) < 4 for g in groups):
            raise CadError(
                "E_GEOM_EMPTY",
                f"zone {spec['name']}: its targets select no faces with volume around them",
                "target the faces around the load path (e.g. the neck's wall)",
                param="tags" if source == "tags" else "model",
            )
        direction = spec["direction"]
        if direction is None:
            direction = _fitted_axis(mesh, face_ids, groups)
        solid = lib.zone_manifold(groups, direction, spec["reach"], float(grow_mm))
        name = _unique(spec["name"], taken)
        zone = MeshModel.from_manifold(solid, feature=name, role="zone")
        zone = zone.evolve(
            meta={
                "zone": {
                    "source": source,
                    "targets": list(spec.get("targets") or []),
                    "direction": [float(c) + 0.0 for c in np.round(direction, 12)],
                    "reach_mm": float(spec["reach"]),
                    "grow_mm": float(grow_mm),
                }
            }
        )
        models[f"zone_{name}"] = zone
        rows.append([name, "solid", lib.direction_deg(direction), float(solid.volume())])
    if models:
        ctx.resolve_warning("W_INTENT_LOST", _RESOLVED)
        ctx.resolve_warning("W_TAG_LOST", _RESOLVED)
    summary = f"{len(rows)} zone{'' if len(rows) == 1 else 's'}" + (
        ": " + ", ".join(f"{r[0]} {r[3]:.1f} mm3" for r in rows[:3]) if rows else ""
    )
    return Result(
        data={"zones": {"cols": list(COLS), "rows": rows}},
        models=models,
        summary=summary,
        method="exact_mesh",
        accuracy={"abs_mm": _band(specs, float(grow_mm))},
    )


def _band(specs: list[dict[str, Any]], grow: float) -> float:
    """How far a zone may reach beyond reach + grow (the icosphere's growth, 1 / ICO_INRADIUS - 1 of it), rounded up
    to two significant digits."""
    from cad_for_ai.lib.pip import zones as lib

    reach = max((float(s["reach"]) for s in specs), default=0.0)
    return lib.round_up((reach + grow) * (1.0 / lib.ICO_INRADIUS - 1.0) + 1e-6)


def _word(text: str) -> str:
    word = _WORD.sub("_", str(text).lower()).strip("_")
    if not word or not word[0].isalpha():
        word = f"zone_{word}" if word else "zone"
    return word[:48]


def _unique(name: str, taken: set[str]) -> str:
    out, k = name, 2
    while out in taken:
        out = f"{name}_{k}"
        k += 1
    taken.add(out)
    return out


def _intent_specs(ctx: Ctx, mesh: Any, reach_mm: float) -> list[dict[str, Any]]:
    from cad_for_ai.lib.pip import zones as lib

    out = []
    for intent in mesh.intents:
        if intent.kind != "solid_zone":
            continue
        params = dict(intent.params)
        reach = params.get("reach_mm")
        out.append(
            {
                "name": intent.id,
                "targets": list(ctx.targets(intent, mesh)),
                "direction": lib.parse_direction(params.get("direction")),
                "reach": float(reach) if isinstance(reach, (int, float)) and reach > 0 else reach_mm,
            }
        )
    return out


def _target_groups(
    ctx: Ctx, mesh: Any, target: str, verts: np.ndarray, tris: np.ndarray, labels: np.ndarray, param: str
) -> tuple[list[np.ndarray], list[int]]:
    """Point groups of a face selector or tag on the mesh (connected face groups, or whole bodies) and the face
    labels selected; a target that selects nothing names `param` (tags, or model for an intent's targets)."""
    import numpy as np

    from cad_for_ai.lib.pip import zones as lib

    try:
        sel = ctx.entities(target, mesh)
    except CadError as err:
        if err.param is not None:
            raise
        raise CadError(
            err.code,
            f"zone target {target!r}: {err.msg}",
            err.fix,
            param=param,
            did_you_mean=err.did_you_mean,
            candidates=err.candidates,
        ) from None
    if sel.kind == "face":
        ids = [int(i) for i in sel.ids]
        return lib.face_groups(verts, tris, np.isin(labels, np.asarray(ids, dtype=np.int64))), ids
    if sel.kind == "body":
        bodies = mesh.body_manifolds()
        out = []
        for i in sel.ids:
            mm = bodies[int(i)].to_mesh()
            out.append(np.asarray(mm.vert_properties, dtype=np.float64)[:, :3])
        return out, []
    raise CadError(
        "E_PARAM_TYPE",
        f"zone target {target!r} selects {sel.kind}s; zones need faces or bodies",
        "select faces (a name, a tag, faces(...)) or bodies()",
        param="tags",
    )


def _fitted_axis(mesh: Any, face_ids: list[int], groups: list[np.ndarray]) -> np.ndarray:
    """The load direction when none is given: the common axis of the selected cylindrical or conical faces (neck
    walls, parallel holes), else the principal axis of the largest point group."""
    import numpy as np

    from cad_for_ai.lib.pip import zones as lib

    axes = []
    for label in face_ids[:64]:
        props = mesh.face_props(label)
        if props.type in ("cyl", "cone") and props.axis is not None:
            axes.append(_z_major(np.asarray(props.axis, dtype=np.float64)))
    if axes and all(abs(float(a @ axes[0])) > 0.999 for a in axes):
        return axes[0]
    return lib.principal_axis(max(groups, key=len))


def _z_major(d: np.ndarray) -> np.ndarray:
    import numpy as np

    d = d / np.linalg.norm(d)
    for c in (d[2], d[0], d[1]):
        if abs(c) > 1e-12:
            return -d if c < 0 else d
    return d


def _auto_specs(ctx: Ctx, model: Any, mesh: Any, printer: str, reach_mm: float) -> list[dict[str, Any]]:
    """One zone per FDM_SPARSE_CORE finding of check.fdm: the flagged neck's layer sections."""
    import numpy as np

    from cad_for_ai.kernel.layers import LayerPlan
    from cad_for_ai.lib.pip import zones as lib

    res = ctx.call("check.fdm", model=model, printer=printer)
    cores = [f for f in res.findings if f.code == "FDM_SPARSE_CORE"]
    if not cores:
        return []
    plan = LayerPlan.from_profile(ctx.profile(printer))
    lo, hi = mesh.bbox()
    tops = lo[2] + plan.tops(hi[2] - lo[2])
    bottoms = np.concatenate([[lo[2]], tops[:-1]])
    mids = (bottoms + np.minimum(tops, hi[2])) / 2.0
    out = []
    for k, f in enumerate(cores):
        fix_params = ((f.fix or {}).get("with") or {}).get("params") or {}
        direction = lib.parse_direction(fix_params.get("direction"))
        at = f.at if f.at is not None else _extent_centre(f.extent)
        if at is None:
            continue
        if f.z_mm is not None:
            z_lo, z_hi = float(f.z_mm[0]), float(f.z_mm[1])
        elif f.extent is not None:
            z_lo, z_hi = float(f.extent[2]), float(f.extent[5])
        else:
            z_lo = z_hi = float(at[2])
        if direction is None:
            direction = _extent_axis(f.extent)
        pick = [i for i, z in enumerate(mids) if z_lo - 1e-6 <= z <= z_hi + 1e-6]
        if not pick:
            pick = [int(np.argmin(np.abs(mids - float(at[2]))))]
        sections = [(float(bottoms[i]), float(min(tops[i], hi[2])), mesh.section(float(mids[i]))) for i in pick]
        pts = lib.neck_points(sections, at, direction)
        if len(pts) < 4:
            continue
        reach = fix_params.get("reach_mm")
        base = _word(f.ref) if f.ref else f"sparse_core{k + 1}"
        out.append(
            {
                "name": base,
                "targets": [f.ref] if f.ref else [],
                "points": pts,
                "direction": direction,
                "reach": float(reach) if isinstance(reach, (int, float)) and reach > 0 else reach_mm,
            }
        )
    return out


def _extent_centre(extent: Any) -> tuple[float, float, float] | None:
    if extent is None:
        return None
    e = [float(v) for v in extent]
    return ((e[0] + e[3]) / 2.0, (e[1] + e[4]) / 2.0, (e[2] + e[5]) / 2.0)


def _extent_axis(extent: Any) -> np.ndarray:
    """The longest side of a finding's extent as the neck axis; +z without one."""
    import numpy as np

    if extent is None:
        return np.array([0.0, 0.0, 1.0])
    e = np.asarray([float(v) for v in extent])
    span = e[3:] - e[:3]
    if float(np.max(span)) <= 1e-9:
        return np.array([0.0, 0.0, 1.0])
    d = np.zeros(3)
    d[int(np.argmax(span))] = 1.0
    return d
