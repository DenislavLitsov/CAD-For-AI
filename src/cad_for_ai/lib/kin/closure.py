"""Bounded position analysis on a joint tree with additional point coincidences.

Constraints are measured in the assembly home frame. The solver leaves the tree
unchanged and returns absolute independent coordinates for replay. Local mobility
uses the rank of the residual Jacobian after removing prescribed coordinates.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.kin.tree import free_joints

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.asm import AsmModel, Joint

_FIX = "fix a free joint or give coincident part names and their two home-frame points_mm"
_TOL = 1e-6


@dataclass(frozen=True)
class Closure:
    a: str
    b: str
    first: np.ndarray
    second: np.ndarray
    branch: str | None

    def residual(self, pose: dict[str, np.ndarray]) -> np.ndarray:
        return (pose[self.a] @ self.first - pose[self.b] @ self.second)[:3]

    def matches(self, model: AsmModel, pose: dict[str, np.ndarray]) -> bool:
        if self.branch is None:
            return True
        links = {j.child: j for j in model.joints}

        def frame(name: str) -> tuple[np.ndarray, np.ndarray]:
            j = links[name]
            delta = pose[j.parent] @ np.linalg.inv(model.placements[j.parent])
            return (delta @ np.r_[j.origin_mm, 1.0])[:3], delta[:3, :3] @ j.axis

        left, u = frame(self.a)
        right, v = frame(self.b)
        if abs(float(u @ v)) < 1 - 1e-7:
            return False
        tip = (pose[self.a] @ self.first)[:3]
        signed = np.cross(right - left, tip - left) @ u
        return signed >= -1e-9 if self.branch == "open" else signed <= 1e-9


def _constraints(
    ctx: Ctx, model: AsmModel, records: list[dict], free: dict[str, Joint]
) -> tuple[dict[str, float], list[Closure]]:
    if len(records) > 128 or len(free) > 64:
        raise CadError(
            "E_TOO_LARGE",
            "too many constraints or free coordinates",
            "solve a subassembly of at most 64 coordinates and 128 constraints",
        )
    home = model.pose({})
    links = {j.child: j for j in model.joints}
    fixed = {}
    loops = []
    for i, rec in enumerate(records):
        key = f"constraints[{i}]"
        if "joint" in rec:
            name = rec["joint"]
            if not isinstance(name, str) or name not in free:
                raise CadError(
                    "E_PARAM_RANGE",
                    f"{key} does not name a free joint",
                    _FIX,
                    param="constraints",
                    allowed=sorted(free),
                )
            unit = free[name].unit
            field = "angle_deg" if unit == "deg" else "distance_mm"
            if set(rec) != {"joint", field}:
                raise CadError("E_PARAM_TYPE", f"{key} needs only joint and {field}", _FIX, param="constraints")
            q = ctx.convert(rec[field], unit, f"{key}.{field}")
            if name in fixed and abs(q - fixed[name]) > 1e-10:
                raise CadError(
                    "E_PARAM_CONFLICT",
                    f"inconsistent values for {name}",
                    "keep one drive value per joint",
                    param="constraints",
                )
            fixed[name] = q
            continue
        names, points, branch = rec.get("coincident"), rec.get("points_mm"), rec.get("branch")
        if (
            set(rec) - {"coincident", "points_mm", "branch"}
            or not isinstance(names, (list, tuple))
            or len(names) != 2
            or not all(isinstance(s, str) and s in model.parts for s in names)
            or names[0] == names[1]
            or not isinstance(points, (list, tuple))
            or len(points) != 2
            or branch not in (None, "open", "crossed")
        ):
            raise CadError("E_PARAM_TYPE", f"invalid coincidence at {key}", _FIX, param="constraints")
        if branch and not all(s in links and links[s].kind == "revolute" for s in names):
            raise CadError(
                "E_PARAM_RANGE",
                "branch selection needs two pivoted links",
                "omit branch or select two parallel revolute links",
                param="constraints",
            )
        local = []
        for j, (part, row) in enumerate(zip(names, points)):
            if not isinstance(row, (list, tuple)) or len(row) != 3:
                raise CadError(
                    "E_PARAM_TYPE", f"{key}.points_mm[{j}] needs three coordinates", _FIX, param="constraints"
                )
            xyz = [ctx.convert(value, "mm", f"{key}.points_mm[{j}][{k}]") for k, value in enumerate(row)]
            local.append(np.linalg.solve(home[part], np.r_[xyz, 1.0]))
        loops.append(Closure(*names, *local, branch))
    return fixed, loops


def _limits(model: AsmModel, free: dict[str, Joint]) -> dict[str, tuple[float, float]]:
    """Project limits through all linear couplings onto their independent drivers."""
    limits = {key: (-math.inf, math.inf) for key in free}
    driven = {c.driven: c for c in model.couplings}
    for joint in model.coordinate_joints():
        if not joint.unit or joint.range is None:
            continue
        a, b, key = 1.0, 0.0, joint.name
        while key in driven:
            c = driven[key]
            a, b, key = a * c.ratio, b + a * c.offset, c.driver
        if not a:
            continue
        lo, hi = sorted((q - b) / a for q in joint.range)
        left, right = limits[key]
        limits[key] = max(lo, left), min(hi, right)
    return limits


def solve(ctx: Ctx, model: AsmModel, constraints: list[dict]) -> dict[str, Any]:
    from scipy.optimize import least_squares

    free = free_joints(model)
    fixed, loops = _constraints(ctx, model, constraints, free)
    limits = _limits(model, free)
    for name, (lo, hi) in limits.items():
        if hi < lo:
            raise CadError(
                "E_PARAM_CONFLICT",
                f"couplings leave no valid interval for {name}",
                "correct the joint limits or couplings",
            )
        if lo == hi:
            if name in fixed and not math.isclose(fixed[name], lo, abs_tol=1e-9):
                raise CadError("E_PARAM_CONFLICT", f"{name} is locked at {lo:g}", "remove the conflicting drive")
            fixed[name] = lo
    model.joint_values(fixed)
    variables = [key for key in free if key not in fixed]
    initial = np.asarray([free[key].home for key in variables], dtype=float)
    lower = np.array([limits[key][0] for key in variables])
    upper = np.array([limits[key][1] for key in variables])
    # Enforce the equivalent driver bounds once. This avoids rejecting finite
    # differences at driven limits through roundoff in chained couplings.
    trial = model.evolve(joints=tuple(replace(j, range=None) for j in model.joints))

    def pose_at(x: np.ndarray) -> dict[str, float]:
        return {**fixed, **{name: float(val) for name, val in zip(variables, x)}}

    def residual(x: np.ndarray) -> np.ndarray:
        ctx.check_cancel()
        pose = trial.pose(pose_at(x))
        return np.concatenate([constraint.residual(pose) for constraint in loops]) if loops else np.zeros(0)

    def norm(x: np.ndarray) -> float:
        return float(np.linalg.norm(residual(x).reshape(-1, 3), axis=1).max(initial=0.0))

    def matches(x: np.ndarray) -> bool:
        pose = trial.pose(pose_at(x))
        return all(loop.matches(trial, pose) for loop in loops)

    best = math.inf
    chosen = None
    rank = 0
    if not loops or not variables:
        best = norm(initial)
        if best <= _TOL and matches(initial):
            chosen = initial
    else:
        rng = np.random.default_rng(42)
        for k in range(min(32, 8 + 4 * len(variables))):
            start = initial.copy()
            if k:
                for i, key in enumerate(variables):
                    spread = 150 if free[key].unit == "deg" else 50
                    lo = max(lower[i], initial[i] - spread)
                    hi = min(upper[i], initial[i] + spread)
                    start[i] = rng.uniform(lo, hi) if lo < hi else np.clip(initial[i], lower[i], upper[i])
            fit = least_squares(
                residual, start, bounds=(lower, upper), jac="3-point", ftol=1e-13, xtol=1e-13, gtol=1e-13, max_nfev=250
            )
            solution = fit.x.copy()
            for i, key in enumerate(variables):
                if free[key].unit == "deg" and not any(c.driver == key for c in model.couplings):
                    nearest = initial[i] + (solution[i] - initial[i] + 180) % 360 - 180
                    if lower[i] <= nearest <= upper[i]:
                        solution[i] = nearest
            error = norm(solution)
            best = min(best, error)
            if error <= _TOL and matches(solution):
                chosen = solution
                singular = np.linalg.svd(fit.jac, compute_uv=False)
                rank = int((singular > max(1e-9, singular[0] * 1e-7)).sum())
                break
    if chosen is None:
        raise CadError(
            "E_GEOM_OP_FAILED",
            f"no solution on the requested branch within {_TOL:g} mm (best residual {best:.6g} mm)",
            "check pivots, joint ranges, drive values and branch",
            param="constraints",
        )
    independent = pose_at(chosen)
    values = model.joint_values(independent)
    angles = [[j.name, values[j.name]] for j in model.coordinate_joints() if j.unit == "deg"]
    return {
        "residual_mm": norm(chosen),
        "dof": len(variables) - rank,
        "angles": {"cols": ["joint", "angle_deg"], "rows": angles},
        "pose": {name: independent[name] for name in free},
    }
