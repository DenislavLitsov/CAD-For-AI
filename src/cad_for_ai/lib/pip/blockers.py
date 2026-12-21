"""Support exclusion volumes, kept in the source coordinate system until plate placement."""

from __future__ import annotations

from typing import TYPE_CHECKING

import manifold3d
import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.pip.zones import face_groups

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx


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
        groups = face_groups(v, t, np.isin(labels, list(sel.ids)))
    elif sel.kind == "body":
        bodies = source.body_manifolds()
        groups = [np.asarray(bodies[i].to_mesh64().vert_properties)[:, :3] for i in sel.ids]
    else:
        raise CadError(
            "E_PARAM_TYPE",
            "blockers require faces or bodies",
            "use a face name, faces(...), bodies() or all",
            param="region",
        )
    if not groups:
        raise CadError("E_REF_NOT_FOUND", "no region to block", "choose existing faces or bodies", param="region")
    if len(groups) > 256:
        raise CadError("E_TOO_LARGE", "more than 256 separate blockers", "select fewer faces or bodies", param="region")
    result = {}
    digest = source.version_hash()
    for i, points in enumerate(groups, 1):
        ctx.check_cancel()
        lo, hi = points.min(axis=0), points.max(axis=0)
        flat = hi - lo < 1e-8
        lo[flat] -= 0.5
        hi[flat] += 0.5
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
