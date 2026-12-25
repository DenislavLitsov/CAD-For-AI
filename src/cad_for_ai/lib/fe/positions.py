"""Sample a driven part with consistent part-local voxels and fixed world loads."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import VERDICT_ORDER, Result
from cad_for_ai.lib.fe.grid import min_wall_mm
from cad_for_ai.lib.fe.loads import parse_loads

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx


def positions(
    ctx: Ctx,
    ref: Any,
    joint: str,
    limits: tuple[float, float],
    steps: int,
    material: str,
    fixtures: list[str],
    loads: list[dict],
    voxel: float | None,
) -> Result:
    if not 2 <= steps <= 128:
        raise CadError(
            "E_PARAM_RANGE", "invalid number of pose samples", "use 2 to 128 inclusive samples", param="steps"
        )
    if not fixtures or not loads:
        raise CadError("E_PARAM_MISSING", "missing fixtures or loads", "give supports and applied loads on one part")
    model = ctx.load(ref, "asm")
    driven = {coupling.driven for coupling in model.couplings}
    moving = {link.name for link in model.coordinate_joints() if link.unit == "deg" and link.name not in driven}
    if joint not in moving:
        raise CadError(
            "E_PARAM_RANGE",
            "the sweep needs an independent rotational axis",
            "choose a free rotation",
            param="joint",
            allowed=sorted(moving),
        )
    fixtures = [ctx.selector(at, model) for at in fixtures]
    applied = [replace(load, at=ctx.selector(load.at, model)) for load in parse_loads(loads)]
    targets = [*fixtures, *(load.at for load in applied)]
    parts = {target.partition("/")[0] for target in targets}
    if len(parts) != 1 or not parts <= set(model.parts) or any(not t.partition("/")[2] for t in targets):
        raise CadError(
            "E_PARAM_TYPE",
            "fixture and load must refer to the same part",
            "use part/face selectors on one assembly component",
            param="fixtures",
        )
    name = next(iter(parts))
    local = [target.partition("/")[2] for target in fixtures]
    component = model.part_model(name)
    if voxel is None:
        voxel = min_wall_mm(ctx.load(component, "mesh")) / 4
    angles = np.linspace(limits[0], limits[1], steps)
    frames = [model.pose({joint: float(angle)})[name] for angle in angles]
    rows = []
    solved = []
    for i, (angle, matrix) in enumerate(zip(angles, frames)):
        ctx.progress(i / steps, f"solving position {i + 1}/{steps}")
        transformed = []
        for load in applied:
            item: dict[str, Any] = {"at": load.at.partition("/")[2]}
            if load.force_n is not None:
                # The same grid and constitutive axes follow the part. Keep
                # gravity-like forces in assembly coordinates. Pressure follows the normal.
                local_force = matrix[:3, :3].T @ np.asarray(load.force_n)
                local_force[np.abs(local_force) < 1e-14 * np.linalg.norm(local_force)] = 0.0
                item["force_n"] = local_force.tolist()
            else:
                item["pressure_mpa"] = load.pressure_mpa
            transformed.append(item)
        response = ctx.call(
            "fe.voxel_static",
            model=component,
            fixtures=local,
            loads=transformed,
            voxel_mm=voxel,
            material=material,
            from_intents=False,
        )
        data = response.data
        if data.get("safety_factor") is None or not data.get("converged"):
            raise CadError(
                "E_GEOM_OP_FAILED",
                f"no converged safety factor at {angle:g} degrees",
                "check that a nonzero load reaches the free part",
            )
        rows.append(
            [float(angle), data["max_disp_mm"], data["safety_factor"], data["max_von_mises_mpa"], response.verdict]
        )
        solved.append(response)
    least = min(range(len(rows)), key=lambda i: rows[i][2])
    angle, _, factor, *_ = rows[least]
    moved = max(row[1] for row in rows)
    # The part has to hold in every position: the worst answer of all solves counts, with the check behind the
    # smallest safety factor.
    verdict = max((response.verdict for response in solved), key=VERDICT_ORDER.__getitem__)
    return Result(
        data={
            "at_deg": angle,
            "min_safety_factor": factor,
            "max_disp_mm": moved,
            "voxel_mm": voxel,
            "part_name": name,
            "evaluated": len(rows),
            "rows": {
                "cols": ["angle_deg", "max_disp_mm", "safety_factor", "max_von_mises_mpa", "verdict"],
                "rows": rows,
            },
        },
        checks=[replace(check) for check in solved[least].checks],
        verdict=verdict,
        method="voxel_sweep",
        accuracy={"voxel_mm": voxel, "stress_rel": solved[least].accuracy["stress_rel"]},
        summary=f"{str(verdict).upper()} SF {factor:.3g} at {angle:g} deg; max disp {moved:.4g} mm; {len(rows)} positions",
    )
