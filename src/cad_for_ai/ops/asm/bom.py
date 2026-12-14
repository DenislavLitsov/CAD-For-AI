"""asm.bom: per-instance material and mass at the assembly's pinned part versions."""

from __future__ import annotations

import math
from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import AsmIn, ProfileRef


@op(
    "asm.bom",
    version="1.0.0",
    accepts=("asm",),
    returns={
        "rows": Metric("table", "part, qty, kind, mass_g, material and spec per instance", shape="table"),
        "total_mass_g": Metric("g", "sum of the part masses", priority=0),
    },
    stability="stable",
    errors=("E_PARAM_MISSING", "E_MODEL_INVALID"),
    keywords=("bill of materials", "parts list", "weight", "assembly mass"),
    validated_by=(
        "tests/ops/asm/test_bom.py::test_hinge_bom",
        "tests/ops/asm/test_bom.py::test_material_fallback_and_duplicate_instances",
    ),
    examples=[Example({"asm": "fixture:asm_hinge"}, expect={"total_mass_g": (27.968, 1e-8)})],
)
def bom(ctx: Ctx, asm: AsmIn, material: ProfileRef | None = None) -> Result:
    """List each assembly part with its material, mass and specification.

    Args:
        asm: assembly with named solid parts.
        material: fallback for unassigned parts, using the configured material when omitted.

    Notes:
        Each named instance counts once, even when two instances use the same solid.
        Masses come from measure.mass. The spec column is null for a part without a specification.
    """
    assembly = ctx.load(asm, "asm")
    if not assembly.parts:
        raise CadError("E_MODEL_INVALID", "the assembly has no parts", "pass an assembly with solids", param="asm")
    rows: list[list[Any]] = []
    methods = set()
    accuracy: dict[str, float] = {}
    fallback = 0
    for name in sorted(assembly.parts):
        if not assembly.parts[name].material:
            fallback += 1
        profile = assembly.parts[name].material or material
        if not profile:
            raise CadError(
                "E_PARAM_MISSING",
                f"part {name!r} has no material for its mass",
                "pass a fallback material or assign materials in asm.create",
                param="material",
                retry={"material": "material:pla"},
            )
        # The display source can refer to an older version or to an in-memory fixture.
        part = assembly.part_model(name)
        measured = ctx.call("measure.mass", model=part, material=profile)
        methods.add(measured.method)
        for key, value in measured.accuracy.items():
            accuracy[key] = max(accuracy.get(key, 0.0), float(value))
        rows.append([name, 1, part.kind, measured.data["mass_g"], profile, part.meta.get("spec")])
    total = math.fsum(row[3] for row in rows)
    method = next((m for m in ("tess", "exact_mesh", "exact_brep") if m in methods), "analytic")
    summary = f"{len(rows)} parts, total mass {total:.6g} g"
    if fallback:
        summary += f", {fallback} using {material}"
    return Result(
        data={
            "rows": {"cols": ["part", "qty", "kind", "mass_g", "material", "spec"], "rows": rows},
            "total_mass_g": total,
        },
        method=method,
        accuracy=accuracy,
        summary=summary,
    )
