"""Translate local IFC element geometry into placed assembly parts.

The bodies of an element are judged by the one rule of kernel.bodies: those that overlap are united, one that is written
inside out is turned round, and one W_BODIES_FAULTY names the elements. A mirrored copy of a part is no fault of the file.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import reader
from cad_for_ai.kernel.asm import AsmModel, PartRef
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.names import NameTable

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.bodies import Bodies

_UNITS = {"m": 1000.0, "cm": 10.0, "mm": 1.0, "in": 25.4, "ft": 304.8}
# items that are written face by face: only their bodies can be inside out in the file
_BY_FACES = (
    "IfcManifoldSolidBrep",
    "IfcTessellatedFaceSet",
    "IfcFaceBasedSurfaceModel",
    "IfcShellBasedSurfaceModel",
    "IfcConnectedFaceSet",
)
_FIX = "export an IFC2X3 or IFC4 STEP file with physical elements and body representations"


def _mirrored_items(doc: Any, product: Any) -> set[int]:
    """The ids of the items (and what they consist of) that an element shows in a mirrored copy."""
    out: set[int] = set()

    def walk(items: Any, mirrored: bool, depth: int = 0) -> None:
        for item in items:
            if item.is_a("IfcMappedItem") and depth < 32:
                walk(item.MappingSource.MappedRepresentation.Items, mirrored != _mirrors(item.MappingTarget), depth + 1)
            elif mirrored:
                out.update(e.id() for e in doc.traverse(item, max_levels=2))

    for representation in product.Representation.Representations:
        walk(representation.Items, False)
    return out


def _mirrors(operator: Any) -> bool:
    if not operator.is_a("IfcCartesianTransformationOperator3D"):
        return False
    given = (operator.Axis1, operator.Axis2, operator.Axis3)
    axes = [tuple(d.DirectionRatios) if d is not None else tuple(e) for d, e in zip(given, np.eye(3))]
    return all(len(a) == 3 for a in axes) and bool(np.linalg.det(axes) < 0)


def _outwards(
    doc: Any, product: Any, v: np.ndarray, t: np.ndarray, ids: np.ndarray, *, agree: bool
) -> tuple[np.ndarray, int]:
    """(the triangles as the file means them, how many of its own faced the other way than their neighbours). The library
    hands over mirrored copies and some solids (blocks, pyramids) with their faces inwards; what is written inside out
    itself stays so, for kernel.bodies to tell. ids: the item of each triangle; agree: turn single triangles, too."""
    from cad_for_ai.kernel.bodies import judge_arrays, orient

    mirrored = _mirrored_items(doc, product)
    t, wrong = t.copy(), 0
    for item in np.unique(ids).tolist():
        rows = np.flatnonzero(ids == item)
        by_faces = item > 0 and any(doc.by_id(item).is_a(kind) for kind in _BY_FACES)
        a, b, c = (v[t[rows, k]] - v[t[rows[0], 0]] for k in range(3))
        if agree:
            t[rows], turned, _ = orient(t[rows], np.linalg.norm(np.cross(b - a, c - a), axis=1))
            wrong += int(turned.sum()) if by_faces else 0
            a, b, c = (v[t[rows, k]] - v[t[rows[0], 0]] for k in range(3))
        if item in mirrored or (not by_faces and (mirrored or np.einsum("ij,ij->", a, np.cross(b, c)) < 0)):
            try:
                rows = rows[judge_arrays(v, t[rows])[1]]
            except CadError:  # not closed by itself
                continue
            t[rows] = t[rows][:, ::-1]
    return t, wrong


def _judged(
    doc: Any, product: Any, v: np.ndarray, t: np.ndarray, ids: np.ndarray, *, ctx: Ctx, agree: bool = False
) -> tuple[Bodies, str]:
    """(the bodies of an element, what is wrong with them in the file)."""
    from cad_for_ai.kernel.bodies import say
    from cad_for_ai.kernel.surface import SurfaceModel

    t, wrong = _outwards(doc, product, v, t, ids, agree=agree)
    # items that touch have corners of their own: one that they share would tie them together
    corner, tris = np.unique(t + len(v) * ids[:, None], return_inverse=True)
    tris = tris.reshape(-1, 3)
    surface = SurfaceModel(verts=v[corner % len(v)], tris=tris, labels=np.ones(len(tris), dtype=np.uint32))
    try:
        found = surface.judged(ctx=ctx)
    except CadError as err:
        if agree or err.code != "E_MODEL_INVALID":
            raise
        return _judged(doc, product, v, t, ids, ctx=ctx, agree=True)
    parts = (
        [f"{wrong} triangle{'s' if wrong > 1 else ''} facing the other way than the rest, turned round"]
        if wrong
        else []
    )
    return found, "; ".join([*parts, say(found)] if found.faults else parts)


def _read(ctx: Ctx, path: Path, units: str | None):
    import ifcopenshell
    import ifcopenshell.geom
    from ifcopenshell.util import element, shape, unit

    if path.stat().st_size > 128 * 1024**2:
        raise CadError("E_TOO_LARGE", "IFC exceeds 128 MiB", "export one building or floor at a time")
    ctx.file_dep(path)
    text = path.read_text(encoding="utf-8-sig")
    if not text.lstrip().startswith("ISO-10303-21;") or "END-ISO-10303-21;" not in text:
        raise CadError("E_MODEL_LOAD", "missing IFC STEP container", _FIX)
    doc = ifcopenshell.file.from_string(text)
    if not str(doc.schema).upper().startswith(("IFC2X3", "IFC4")):
        raise CadError("E_MODEL_LOAD", "unsupported IFC schema", _FIX)
    storeys = doc.by_type("IfcBuildingStorey")
    declared = unit.get_project_unit(doc, "LENGTHUNIT")
    mm = float(unit.calculate_unit_scale(doc)) * 1000 if declared is not None else 1000.0
    if not 0 < mm < math.inf:
        raise CadError("E_MODEL_LOAD", "invalid IFC length unit", _FIX)
    scale = mm if units is None else _UNITS[units]
    if units is not None and declared is not None and not math.isclose(mm, scale):
        ctx.warn("W_UNITS_ASSUMED", f"{units} replaces the assigned IFC length unit of {mm:g} mm. Verify dimensions.")
    if units is None and declared is None:
        ctx.warn("W_UNITS_ASSUMED", "IFC has no length assignment. Assuming metres, verify dimensions.")
    # IfcOpenShell emits SI metres for both vertices and placement translations.
    to_mm = 1000 * scale / mm
    entries = [o for o in doc.by_type("IfcElement") if not o.is_a("IfcFeatureElementSubtraction")]
    if len(entries) > 20000:
        raise CadError("E_TOO_LARGE", "more than 20,000 IFC elements", "export a smaller subset")
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", False)
    settings.set("weld-vertices", True)
    settings.set("convert-back-units", False)
    models = {}
    refs = {}
    matrices = {}
    rows = []
    skipped = []
    faulty = []
    triangles = 0
    for i, product in enumerate(sorted(entries, key=lambda p: p.id())):
        ctx.progress(i / len(entries), f"reading building element {i + 1}/{len(entries)}")
        kind = product.is_a()
        name = f"{kind[3:].lower()}_{product.id()}"
        if not product.Representation:
            skipped.append([name, kind, "no body representation"])
            continue
        try:
            geometry = ifcopenshell.geom.create_shape(settings, product)
            v = np.asarray(shape.get_vertices(geometry.geometry), dtype=float) * to_mm
            t = np.asarray(shape.get_faces(geometry.geometry), dtype=np.int64)
            transform = np.array(shape.get_shape_matrix(geometry), dtype=float, copy=True)
            transform[:3, 3] *= to_mm
            if (
                not len(t)
                or v.shape[1:] != (3,)
                or not np.isfinite(v).all()
                or t.shape[1:] != (3,)
                or t.min() < 0
                or t.max() >= len(v)
                or not np.isfinite(transform).all()
                or not np.allclose(transform[:3, :3].T @ transform[:3, :3], np.eye(3), atol=1e-6)
            ):
                raise ValueError("invalid or empty part")
            triangles += len(t)
            if triangles > ctx.settings.max_tris:
                raise CadError("E_TOO_LARGE", "IFC exceeds the workspace triangle limit", "export fewer elements")
            ids = np.asarray(getattr(geometry.geometry, "item_ids", ()), dtype=np.int64)
            ids = ids if len(ids) == len(t) else np.zeros(len(t), dtype=np.int64)
            found, wrong = _judged(doc, product, v, t, ids, ctx=ctx)
            if found.empty:
                raise ValueError("no volume")
            part = MeshModel(manifold=found.solid, names=NameTable({1: name + ".surface"}))
            storey = element.get_container(product, ifc_class="IfcBuildingStorey")
        except CadError as err:
            if err.code != "E_MODEL_INVALID":
                raise
            skipped.append([name, kind, "non-solid body"])
            continue
        except (RuntimeError, ValueError, TypeError, AttributeError, IndexError):
            skipped.append([name, kind, "unsupported or invalid geometry"])
            continue
        info = {
            "ifc_id": str(product.GlobalId),
            "ifc_type": kind,
            "ifc_name": str(product.Name or "")[:255],
            "ifc_storey": str(storey.Name or "")[:255] if storey else None,
        }
        part = part.evolve(meta={**part.meta, **info})
        models[name] = part
        refs[name] = PartRef(part.version_hash(), name)
        matrices[name] = transform
        rows.append([name, kind, info["ifc_id"], info["ifc_name"], info["ifc_storey"], part.tris(), part.volume_mm3()])
        if wrong:
            faulty.append((abs(found.volume_mm3 - found.sum_mm3), name, wrong))
    if not models:
        raise CadError("E_GEOM_EMPTY", "no solid building elements were read", _FIX)
    if skipped:
        ctx.warn(
            "W_ATTRIBUTES_LOST",
            f"{len(skipped)} IFC elements without supported solids. Check the skipped table.",
            lost=["geometry"],
        )
    if faulty:
        worst = sorted(faulty, key=lambda f: (-f[0], f[1]))
        more = f"; and {len(worst) - 3} more elements" if len(worst) > 3 else ""
        ctx.warn(
            "W_BODIES_FAULTY",
            f"{path.name}: the bodies of {len(worst)} element{'s' if len(worst) > 1 else ''} were put right: "
            + "; ".join(f"{name}: {text}" for _, name, text in worst[:3])
            + more,
        )
    for model in models.values():
        ctx.workspace.store_object(model)
    meta = {
        "format": "ifc",
        "source": path.name,
        "units_source": "override" if units else "file" if declared else "assumed",
        "scale_applied": scale,
        "schema": doc.schema,
        "elements": rows,
        "skipped": skipped,
        "storeys": len(storeys),
    }
    asm = AsmModel(parts=refs, placements=matrices, meta=meta)
    return asm.with_parts(models)


@reader("ifc", exts=(".ifc",), produces=("asm",), units="file")
def read_ifc(path: Path, *, ctx: Ctx, units: str | None = None, **opts: Any) -> AsmModel:
    """IFC2X3 or IFC4 building products in a placed assembly."""
    ctx.require("ifc")
    if units is not None and units not in _UNITS:
        raise CadError("E_PARAM_RANGE", "invalid length override", "specify mm, cm, m, in or ft", param="units")
    if not path.is_file():
        raise CadError("E_REF_NOT_FOUND", "IFC file missing", "check path", param="path")
    try:
        return _read(ctx, path, units)
    except CadError:
        raise
    except ImportError as err:
        raise CadError("E_DEP_MISSING", "IfcOpenShell is unavailable", 'install "cad-for-ai[ifc]"') from err
    except Exception as err:
        raise CadError("E_MODEL_LOAD", f"invalid IFC input ({type(err).__name__})", _FIX, param="path") from err
