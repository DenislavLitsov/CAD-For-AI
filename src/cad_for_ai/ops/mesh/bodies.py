"""mesh.bodies: list, split, keep the largest or drop the small bodies of a mesh (section 8.5)."""

from __future__ import annotations

from typing import Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn, Volume

MAX_PARTS = 20  # split returns at most this many models (each is one more entry in the envelope)


@op(
    "mesh.bodies",
    version="1.0.0",
    produces="mesh",
    accepts=("mesh", "brep"),
    returns={
        "bodies": Metric("table", "id volume_mm3 bbox_min_mm bbox_max_mm per body (kernel body order)", shape="table"),
        "count": Metric("count", "bodies of the input", priority=0),
        "kept": Metric("count", "bodies in the result", priority=0),
        "kept_ids": Metric("count", "ids (bodies table) of the bodies in the result", shape="list"),
    },
    cost="fast",
    stability="stable",
    errors=("E_GEOM_EMPTY", "E_TOO_LARGE"),
    keywords=("shells", "islands", "separate", "loose parts", "connected components", "remove debris"),
    validated_by=(
        "tests/ops/mesh/test_bodies.py::test_list_and_split",
        "tests/ops/mesh/test_bodies.py::test_drop_small_removes_a_sliver",
        "tests/ops/mesh/test_bodies.py::test_keep_largest",
    ),
    examples=[Example({"model": "fixture:two_boxes", "action": "list"}, expect={"count": (2, 0)})],
)
def bodies(
    ctx: Ctx,
    model: MeshIn,
    action: Literal["list", "split", "keep_largest", "drop_small"] = "list",
    min_volume_mm3: Volume = 0.01,
) -> Result:
    """List a mesh's bodies, split them into models, keep the largest or drop small ones.

    Args:
        model: the mesh (B-reps are tessellated).
        action: list (no model), split (models.part0, part1, ... saved as <base>-part<k>; at most 20 bodies),
            keep_largest (models.out; ties: the first in body order) or drop_small (models.out without the bodies
            below min_volume_mm3).
        min_volume_mm3: drop_small keeps bodies of at least this volume.

    Notes:
        Bodies follow the kernel's one body order (bbox min corner x, then y, then z; then max corner; then
        volume), the order kernel.select's bodies(...) and voxel regions use. Kept bodies are joined exactly
        (no boolean, so none is dropped as a sliver).
    """
    from cad_for_ai.lib.meshops import labels as lab

    mesh = ctx.load(model, "mesh")
    parts = mesh.decompose()  # type: ignore[attr-defined]
    rows: list[dict[str, Any]] = []
    for k, p in enumerate(parts):
        lo, hi = p.bbox()
        rows.append({"id": k, "volume_mm3": p.volume_mm3(), "bbox_min_mm": list(lo), "bbox_max_mm": list(hi)})
    data: dict[str, Any] = {"bodies": rows, "count": len(parts)}
    models: dict[str, Any] = {}
    kept = list(range(len(parts)))
    if action == "split":
        if len(parts) > MAX_PARTS:
            vols = sorted((p.volume_mm3() for p in parts), reverse=True)
            retry = None
            if vols[MAX_PARTS - 1] > vols[MAX_PARTS]:  # a threshold between them keeps the 20 largest
                retry = {"action": "drop_small", "min_volume_mm3": (vols[MAX_PARTS - 1] + vols[MAX_PARTS]) / 2.0}
            raise CadError(
                "E_TOO_LARGE",
                f"{len(parts)} bodies: split returns at most {MAX_PARTS} models",
                "drop the small bodies first (action=drop_small), or cut the model into groups with mesh.split",
                param="action",
                retry=retry,
            )
        for k, p in enumerate(parts):
            models[f"part{k}"] = p
    elif action == "keep_largest":
        kept = [max(range(len(parts)), key=lambda k: (parts[k].volume_mm3(), -k))]
        models["out"] = parts[kept[0]]
    elif action == "drop_small":
        kept = [k for k, p in enumerate(parts) if p.volume_mm3() >= float(min_volume_mm3)]
        if not kept:
            raise CadError(
                "E_GEOM_EMPTY",
                f"every body is below min_volume_mm3 {min_volume_mm3:g}",
                "lower min_volume_mm3",
                param="min_volume_mm3",
            )
        models["out"] = parts[kept[0]] if len(kept) == 1 else lab.compose_bodies(mesh, kept)  # type: ignore[arg-type]
    data["kept"] = len(kept)
    data["kept_ids"] = kept
    return Result(data=data, models=models, method="exact_mesh", accuracy={"rel": 1e-9})
