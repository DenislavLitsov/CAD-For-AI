"""Support exclusion volumes, kept in the source coordinate system until plate placement.

A slicer cuts part and blocker at the middle of every layer and takes the blocker away from the overhang of that same
layer only. The first layer of a roof is therefore cut up to one layer height above the roof, where a box that ends at
the roof has nothing. So the box of a group of faces reaches REACH_MM above the highest face that looks down, and is
at least 2 REACH_MM thick along every axis (a flat face has no thickness, and after a round trip through a single
precision file and a turn it is flat to about 1e-6 mm only). It ends at the faces everywhere else, so the overhang of
a neighbour keeps its support. The layers of a whole body all lie inside its own box.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import manifold3d
import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.pip.zones import face_group_ids

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx

REACH_MM = 0.5  # more than half a layer, and than a whole one of the usual nozzles
DOWN_Z = -0.01  # the normal's z of faces that look down (not of walls that are upright to rounding)


def _face_boxes(verts: np.ndarray, tris: np.ndarray, mask: np.ndarray) -> list[tuple[np.ndarray, np.ndarray]]:
    """The (min, max) corners of one box per connected group of the masked triangles (module docstring)."""
    a, b, c = (verts[tris[mask][:, k]] for k in range(3))
    normal = np.cross(b - a, c - a)
    down = np.unique(tris[mask][normal[:, 2] < DOWN_Z * np.linalg.norm(normal, axis=1)])
    boxes = []
    for ids in face_group_ids(tris, mask):
        lo, hi = verts[ids].min(axis=0), verts[ids].max(axis=0)
        middle = (lo + hi) / 2.0
        lo, hi = np.minimum(lo, middle - REACH_MM), np.maximum(hi, middle + REACH_MM)
        roof = verts[np.intersect1d(ids, down), 2]
        if len(roof):
            hi[2] = max(hi[2], roof.max() + REACH_MM)
        boxes.append((lo, hi))
    return boxes


def blockers(ctx: Ctx, source: MeshModel, region: str) -> dict[str, MeshModel]:
    """One bounded box per connected face group or selected body."""
    sel = ctx.entities(region, source)
    if sel.model is not source:
        if sel.model is None or ctx.load(sel.model, "mesh").version_hash() != source.version_hash():
            raise CadError(
                "E_PARAM_RANGE",
                "the region belongs to another model",
                "select a face or body of the input revision",
                param="region",
            )
        # A qualified B-rep selection uses face indices. Resolve it on the actual mesh labels.
        if sel.model.kind == "brep":
            sel = ctx.entities(region.split("::", 1)[-1], source)
    if sel.kind == "face":
        v, t, labels = source.arrays()
        boxes = _face_boxes(v, t, np.isin(labels, list(sel.ids)))
    elif sel.kind == "body":
        bodies = source.body_manifolds()
        bounds = [np.asarray(bodies[i].bounding_box()) for i in sel.ids]
        boxes = [(b[:3], b[3:]) for b in bounds]
    else:
        raise CadError(
            "E_PARAM_TYPE",
            "blockers require faces or bodies",
            "use a face name, faces(...), bodies() or all",
            param="region",
        )
    if not boxes:
        raise CadError("E_REF_NOT_FOUND", "no region to block", "choose existing faces or bodies", param="region")
    if len(boxes) > 256:
        raise CadError("E_TOO_LARGE", "more than 256 separate blockers", "select fewer faces or bodies", param="region")
    result = {}
    digest = source.version_hash()
    for i, (lo, hi) in enumerate(boxes, 1):
        ctx.check_cancel()
        box = manifold3d.Manifold.cube(tuple(hi - lo)).translate(tuple(lo))
        zone = MeshModel.from_manifold(box, feature=ctx.feature, role="blocker")
        result[f"zone_{i}"] = zone.evolve(
            meta={
                "zone": {
                    "kind": "support_blocker",
                    "role": "modifier",
                    "source_hash": digest,
                    "region": region,
                    "settings": {"enable_support": False},
                }
            }
        )
    return result
