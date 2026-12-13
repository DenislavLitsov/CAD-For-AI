"""Reserved contracts of the sdf namespace (section 7.4, work_packages.json WP-mesh "reserved"): typed signatures with
one analytic acceptance case each; calling them gives E_NOT_IMPLEMENTED with the plugin command."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.types import MeshIn, NonNegLength, PosLength


@interface(
    "sdf.from_mesh_blend",
    version="1.0.0",
    returns={"volume_mm3": Metric("mm3", "volume of the blended solid", priority=0)},
    produces="mesh",
    acceptance=[
        Case(
            {"model": "fixture:cube", "blend_mm": 0, "voxel_mm": 0.25},
            {"volume_mm3": (1000.0, 0.01)},
            "no blend reproduces the input within the voxel bound: 10^3 = 1000 +- 1 % at voxel 0.25",
        )
    ],
)
def from_mesh_blend(model: MeshIn, blend_mm: NonNegLength, voxel_mm: PosLength = 0.25) -> Any:
    """Turn a closed mesh into a signed distance field and round its edges by blend_mm (planned).

    Args:
        model: a closed mesh (B-reps are tessellated).
        blend_mm: radius of the soft blend on convex and concave edges (0 = the input within the voxel bound).
        voxel_mm: grid size of the field; the surface lies within voxel/2 of the blended field's zero level.

    Notes:
        Lets a mesh join an sdf.sculpt program as a part (smooth union with sculpted parts).
    """
