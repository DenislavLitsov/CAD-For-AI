"""Translate local IFC element geometry into placed assembly parts."""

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

_UNITS = {"m": 1000.0, "cm": 10.0, "mm": 1.0, "in": 25.4, "ft": 304.8}
_FIX = "export an IFC2X3 or IFC4 STEP file with physical elements and body representations"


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
            part = MeshModel.from_arrays(
                v, t, np.ones(len(t), dtype=np.uint32), NameTable({1: name + ".surface"}), feature=name
            )
            if part.volume_mm3() <= 0:
                raise ValueError("non-positive volume")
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
        rows.append([name, kind, info["ifc_id"], info["ifc_name"], info["ifc_storey"], len(t), part.volume_mm3()])
    if not models:
        raise CadError("E_GEOM_EMPTY", "no solid building elements were read", _FIX)
    if skipped:
        ctx.warn(
            "W_ATTRIBUTES_LOST",
            f"{len(skipped)} IFC elements without supported solids. Check the skipped table.",
            lost=["geometry"],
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
