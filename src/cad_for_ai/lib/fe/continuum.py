"""Linear static, modal, heat and prestress stability analyses on quadratic tetrahedra."""

from __future__ import annotations

import io
import math
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Check, Result, expected_verdict
from cad_for_ai.core.units import format_number
from cad_for_ai.lib.fe import quadratic as fem
from cad_for_ai.lib.fe.loads import parse_loads
from cad_for_ai.lib.fe.materials import isotropic_d
from cad_for_ai.lib.fe.peak import peak_band
from cad_for_ai.lib.fe.recover import von_mises
from cad_for_ai.lib.fe.solve import equilibrium, reactions
from cad_for_ai.lib.fe.strength import explain_near, factor_checks, linear_holds
from cad_for_ai.lib.fe.tetra import Tetrahedra, generate

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx

_FIX = "check the fixtures, ensure one connected part and try a different size_mm"
_LOAD_FACTOR_REL = 0.03  # first buckling factor against Euler columns, down to half an element across the thickness
_SPREAD = "for the spread of the material values"


def _property(material: Any, key: str) -> float:
    val = material.get(key)
    valid = type(val) in (float, int) and math.isfinite(val)
    if not valid or (not -1 < val < 0.5 if key == "poisson_ratio" else val <= 0):
        raise CadError(
            "E_PROFILE_INVALID",
            f"material needs a usable {key}",
            "choose a material with the required physical properties",
            param="material",
        )
    return float(val)


def _factor(matrix: Any) -> Any:
    from scipy.sparse.linalg import splu

    try:
        # Constrained elasticity and conduction matrices should be positive definite.
        lu = splu(matrix.tocsc(), permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.0, options={"SymmetricMode": True})
    except RuntimeError as err:
        raise CadError("E_GEOM_OP_FAILED", "singular stiffness matrix", _FIX) from err
    pivots = lu.U.diagonal()
    if not np.all(np.isfinite(pivots)) or pivots.min() <= pivots.max() * 1e-14:
        raise CadError("E_GEOM_OP_FAILED", "singular or ill-conditioned stiffness matrix", _FIX)
    return lu


def _metadata(grid: Tetrahedra, volumes: np.ndarray) -> dict[str, Any]:
    volume = float(volumes.sum())
    source = grid.source.volume_mm3()
    error = abs(volume - source) / source
    if error > 0.03:
        raise CadError(
            "E_GEOM_OP_FAILED",
            f"the tetrahedral volume differs from the source mesh by {error:.1%}",
            "reduce size_mm or inspect thin walls and cavities",
            param="size_mm",
        )
    return {
        "size_mm": grid.size,
        "elements": len(grid.cells),
        "nodes": len(grid.xyz),
        "mesh_method": grid.engine,
        "mesh_volume_mm3": volume,
        "volume_error_ratio": error,
    }


def _field(ctx: Ctx, grid: Tetrahedra, **arrays: Any) -> dict[str, str]:
    from cad_for_ai.lib.fe.field_samples import continuum_samples

    if "von_mises_mpa" in arrays:
        basis, _ = fem._basis(fem.QUADRATURE)
        points = (basis @ grid.xyz[grid.cells]).reshape(-1, 3)
        channels = [
            ("von_mises_mpa", points, arrays["von_mises_mpa"].ravel()),
            ("displacement_mm", grid.xyz, np.linalg.norm(arrays["displacement_mm"], axis=1)),
        ]
    elif "temperature_degc" in arrays:
        channels = [("temperature_degc", grid.xyz, arrays["temperature_degc"])]
    else:
        channels = [("mode", grid.xyz, np.linalg.norm(shape, axis=1)) for shape in arrays["modes"]]
    samples = continuum_samples(
        channels, result=ctx.rid, source_hash=grid.source_hash, kind=grid.source_kind, op=ctx.op
    )
    buffer = io.BytesIO()
    np.savez_compressed(buffer, points_mm=grid.xyz, cells=grid.cells, boundary=grid.faces, labels=grid.labels, **arrays)
    return {
        "field": ctx.artifact("field", buffer.getvalue(), "npz"),
        "field_samples": ctx.artifact("fe_nodes", samples),
    }


def _loads(ctx: Ctx, grid: Tetrahedra, loads: list[dict]) -> tuple[np.ndarray, float]:
    force = np.zeros_like(grid.xyz)
    magnitude = 0.0
    for load in parse_loads(loads):
        faces = grid.select(ctx, load.at)
        weights, outward = fem.boundary_weights(grid, faces)
        area = float(weights.sum())
        if load.force_n is not None:
            value = np.asarray(load.force_n, dtype=float)
            nodal = weights[:, :, None] * value / area
            magnitude += float(np.linalg.norm(value))
        else:
            assert load.pressure_mpa is not None
            nodal = -load.pressure_mpa * outward
            magnitude += abs(load.pressure_mpa) * area
        np.add.at(force, grid.faces[faces], nodal)
    if not magnitude > 0 or not np.isfinite(force).all():
        raise CadError(
            "E_PARAM_RANGE",
            "no finite, nonzero reference load",
            "use a face force_n vector or pressure_mpa",
            param="loads",
        )
    return force.ravel(), magnitude


def _fixed(ctx: Ctx, grid: Tetrahedra, fixtures: list[str]) -> np.ndarray:
    if not fixtures:
        raise CadError(
            "E_PARAM_MISSING", "no support faces", "supply one or more fixed face selectors", param="fixtures"
        )
    fixed = np.zeros(len(grid.xyz), bool)
    for name in fixtures:
        fixed[grid.faces[grid.select(ctx, name)]] = True
    if fixed.all():
        raise CadError(
            "E_PARAM_RANGE", "all nodes are fixed", "leave part of the domain free or reduce size_mm", param="fixtures"
        )
    return np.repeat(fixed, 3)


def _relative(lhs: np.ndarray, rhs: np.ndarray) -> float:
    return float(np.linalg.norm(lhs - rhs) / max(np.linalg.norm(lhs), np.linalg.norm(rhs), 1e-24))


def _static(
    ctx: Ctx, grid: Tetrahedra, elasticity: np.ndarray, k: Any, factor: Any, fixed: np.ndarray, force: np.ndarray
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    free = ~fixed
    if np.linalg.norm(force[free]) < 1e-12 * np.linalg.norm(force) or not np.any(force[free]):
        raise CadError(
            "E_PARAM_CONFLICT",
            "no net force on free nodes",
            "move the load away from fixed faces or check cancelling loads",
            param="loads",
        )
    u = np.zeros(len(force))
    u[free] = factor.solve(force[free])
    react = reactions(k, u, force, fixed)
    balance = equilibrium(grid.xyz, force, react)
    residual = _relative((k @ u)[free], force[free])
    if not np.isfinite(u).all() or not max(residual, balance.worst) <= 1e-6:
        raise CadError(
            "E_GEOM_OP_FAILED",
            f"force, moment or solution residual exceeds 1e-6 ({max(residual, balance.worst):.3g})",
            _FIX,
        )
    stress = fem.stresses(ctx, grid, elasticity, u)
    data = {
        "applied_force_n": balance.applied.tolist(),
        "reaction_force_n": balance.reaction.tolist(),
        "residual_ratio": residual,
        "balance_error_ratio": balance.worst,
        "strain_energy_nmm": 0.5 * float(u @ force),
    }
    return u, stress, data


def _modes(
    ctx: Ctx, k: Any, other: Any, factor: Any, n: int, free: np.ndarray, *, buckling: bool
) -> tuple[np.ndarray, np.ndarray, float]:
    from scipy.sparse.linalg import ArpackError, LinearOperator, eigsh

    if n >= k.shape[0]:
        raise CadError("E_PARAM_RANGE", "too few free coordinates for the requested modes", "reduce n", param="n")

    def solve(x: np.ndarray) -> np.ndarray:
        ctx.check_cancel()
        return factor.solve(x)

    inverse = LinearOperator(k.shape, matvec=solve, dtype=float)
    seed = np.random.default_rng(42).standard_normal(k.shape[0])
    try:
        if buckling:
            # -Kg u = (1 / critical factor) K u keeps the right-hand matrix SPD.
            vals, vec = eigsh(-other, k=n, M=k, Minv=inverse, which="LA", v0=seed, tol=1e-9, maxiter=75)
        else:
            vals, vec = eigsh(k, k=n, M=other, sigma=0.0, OPinv=inverse, which="LM", v0=seed, tol=1e-9, maxiter=1000)
    except ArpackError as exc:
        raise CadError("E_GEOM_OP_FAILED", "the eigenproblem did not converge", _FIX) from exc
    if np.any(vals <= 0) or not np.isfinite(vals).all():
        raise CadError(
            "E_GEOM_OP_FAILED",
            "no positive mode for the requested loading",
            "check compressive loading, supports and number of modes",
        )
    factors = 1 / vals if buckling else np.sqrt(vals) / math.tau
    order = np.argsort(factors)
    fields = np.zeros((n, len(free)))
    error = 0.0
    for row, i in enumerate(order):
        mode = vec[:, i]
        lhs, rhs = (-other @ mode, vals[i] * (k @ mode)) if buckling else (k @ mode, vals[i] * (other @ mode))
        error = max(error, _relative(lhs, rhs))
        fields[row, free] = mode
        scale = float(np.max(np.linalg.norm(fields[row].reshape(-1, 3), axis=1)))
        sign = math.copysign(1.0, mode[np.argmax(np.abs(mode))])
        fields[row] *= sign / scale
    if not error <= 1e-5:
        raise CadError("E_GEOM_OP_FAILED", f"mode residual {error:.3g} exceeds 1e-5", _FIX)
    return factors[order], fields.reshape(n, -1, 3), error


def _plain(value: float, digits: int = 5) -> str:
    """Significant digits without an exponent: loads and factors range over many powers of ten."""
    return format_number(float(f"{value:.{digits}g}"))


def mechanical(
    ctx: Ctx, ref: Any, material: str, fixtures: list[str], loads: list[dict], size: float | None, kind: str, n: int = 1
) -> Result:
    if not 1 <= n <= 24:
        raise CadError("E_PARAM_RANGE", "mode count outside 1..24", "use between 1 and 24 modes", param="n")
    if kind != "modal" and not loads:
        raise CadError("E_PARAM_MISSING", "no load case", "pass at least one force or pressure", param="loads")
    mat = ctx.profile(material)
    spread = float(mat.get("uncertainty_ratio") or 0.0)
    uncertain = (spread, _SPREAD)
    elastic = isotropic_d(_property(mat, "e_mpa"), _property(mat, "poisson_ratio"))
    grid = generate(ctx, ref, size, divisions=3 if kind == "static" else 2)
    fixed = _fixed(ctx, grid, fixtures)
    free = ~fixed
    ctx.progress(0.25, "integrating quadratic elements")
    k, vol = fem.stiffness(ctx, grid, elastic)
    data = _metadata(grid, vol)
    a = k[free][:, free].tocsc()
    ctx.progress(0.5, "factoring the constrained stiffness")
    factor = _factor(a)
    ctx.progress(0.65, "solving for " + kind + " response")
    if kind == "modal":
        density = _property(mat, "density_g_cm3")
        mass = fem.mass(grid, vol, density)
        freq, modes, error = _modes(ctx, a, mass[free][:, free], factor, n, free, buckling=False)
        data.update(freqs_hz=freq.tolist(), mass_g=float(vol.sum()) * density / 1000, residual_ratio=error)
        return _result(data, _field(ctx, grid, freqs_hz=freq, modes=modes, fixed=fixed.reshape(-1, 3)))
    force, total = _loads(ctx, grid, loads)
    u, stress, static = _static(ctx, grid, elastic, k, factor, fixed, force)
    if kind == "buckling":
        # A predominantly tensile preload can leave minute local compressive
        # stresses near clamps. Their eigenvalues are not a global column load.
        mean = np.average(stress.mean(axis=1), weights=vol, axis=0)
        principal = np.linalg.eigvalsh(mean[[[0, 5, 4], [5, 1, 3], [4, 3, 2]]])
        if principal[0] >= -1e-9 * max(principal[-1], 0.0):
            raise CadError(
                "E_PARAM_RANGE",
                "no compressive principal stress in the mean preload",
                "use a compressive reference load for the global buckling check",
                param="loads",
            )
        kg = fem.geometric(ctx, grid, stress)
        vals, modes, error = _modes(ctx, a, kg[free][:, free], factor, n, free, buckling=True)
        data.update(
            load_factors=vals.tolist(),
            critical_load_n=float(vals[0]) * total,
            reference_load_n=total,
            residual_ratio=max(error, static["residual_ratio"]),
            balance_error_ratio=static["balance_error_ratio"],
        )
        first = float(vals[0])
        checks = factor_checks(
            "load_factor", first, _LOAD_FACTOR_REL + spread, "critical load / applied load of the first mode"
        )
        explain_near(ctx, "Load factor", first, [(_LOAD_FACTOR_REL, "for the solve"), uncertain])
        accuracy = {"load_factor_rel": _LOAD_FACTOR_REL}
        text = f"load factor {_plain(first)}; elastic critical load {_plain(first * total)} N"
        # The eigenproblem knows no strength: it also gives a high factor for a short column that is crushed long before.
        strength = _strength(ctx, mat)
        if strength is not None:
            # The rim of a held face yields first, but that crushes no column.
            away = ~fixed.reshape(-1, 3)[grid.cells].any(axis=(1, 2))
            vm = np.where(away[:, None] | ~away.any(), von_mises(stress), 0.0)
            peak = float(vm.max())
            safety = strength / peak
            band, why, advice = peak_band(grid, vm, fixed)
            checks += factor_checks(
                "safety_factor", safety, band + spread, "yield / largest stress away from the held faces"
            )
            explain_near(ctx, "SF", safety, [(band, why), uncertain], advice)
            data["safety_factor"] = safety
            accuracy["stress_rel"] = band
            text += f"; SF {_plain(safety, 3)}{', yields first' if safety < first else ''}"
            if safety < 2 * first:  # where calc.column leaves Euler's formula for Johnson's
                ctx.warn(
                    "W_ESTIMATE",
                    f"The part yields at about {_plain(safety * total, 3)} N. critical_load_n is an elastic value and too "
                    "high when it lies above half of that load.",
                )
        return _result(
            data,
            _field(ctx, grid, load_factors=vals, modes=modes, preload_mpa=stress, fixed=fixed.reshape(-1, 3)),
            checks=checks,
            complete=strength is not None,
            accuracy=accuracy,
            text=text,
        )
    vm = von_mises(stress)
    idx, point = np.unravel_index(vm.argmax(), vm.shape)
    shape, _ = fem._basis(fem.QUADRATURE)
    at = shape[point] @ grid.xyz[grid.cells[idx]]
    disp = np.linalg.norm(u.reshape(-1, 3), axis=1)
    peak = float(vm.max())
    moved = float(disp.max())
    safety = _property(mat, "yield_mpa") / peak if peak > 0 else None
    data.update(static)
    data.update(
        max_disp_mm=moved,
        max_von_mises_mpa=peak,
        safety_factor=safety,
        peak_at_mm=at.tolist(),
        max_disp_at_mm=grid.xyz[disp.argmax()].tolist(),
    )
    band, why, advice = peak_band(grid, vm, fixed)
    explain_near(ctx, "SF", safety, [(band, why), uncertain], advice)
    files = _field(
        ctx,
        grid,
        displacement_mm=u.reshape(-1, 3),
        stress_mpa=stress,
        von_mises_mpa=vm,
        fixed=fixed.reshape(-1, 3),
        applied_n=force.reshape(-1, 3),
    )
    return _result(
        data,
        files,
        checks=factor_checks(
            "safety_factor",
            safety,
            band + spread,
            "yield / peak stress; tolerance from accuracy.stress_rel and the material's uncertainty_ratio",
        ),
        complete=linear_holds(ctx, moved, float(np.ptp(grid.xyz, axis=0).max())),
        accuracy={"stress_rel": band},
        text=f"SF {'-' if safety is None else _plain(safety, 3)}; max disp {moved:.4g} mm; peak {peak:.4g} MPa",
    )


def _strength(ctx: Ctx, mat: Any) -> float | None:
    """The stress at which the material gives way, for a judgement that comes besides the solve: without a yield
    strength the tensile strength, as in fe.voxel_static, and None with a warning when the profile has neither."""
    for key in ("yield_mpa", "uts_mpa"):
        if mat.get(key) is not None:
            if key == "uts_mpa":
                ctx.warn("W_ESTIMATE", "The material has no yield_mpa. Its tensile strength uts_mpa is used instead.")
            return _property(mat, key)
    ctx.warn("W_ESTIMATE", "The material has neither yield_mpa nor uts_mpa, so only elastic buckling is judged.")
    return None


def _result(
    data: dict[str, Any],
    files: dict[str, str],
    checks: Sequence[Check] = (),
    complete: bool = True,
    accuracy: dict[str, float] = {},  # noqa: B006 - never mutated
    text: str | None = None,
) -> Result:
    """The reply of a solve, judged by its checks. `text` follows the verdict in the summary line. `complete` is False
    when the solution is no evidence or a part of the question stays open."""
    checks = list(checks)
    verdict = expected_verdict(checks, op_verdict=None if complete else "incomplete")
    if verdict and text:
        text = f"{verdict.upper()} {text}"
    return Result(
        data=data,
        files=files,
        checks=checks,
        verdict=verdict,
        method="quadratic_tetrahedra",
        accuracy={"element_mm": data["size_mm"], **accuracy},
        summary=text,
    )


def thermal(
    ctx: Ctx, ref: Any, material: str, temps: dict[str, Any], flux: list[dict], size: float | None
) -> tuple[dict[str, Any], dict[str, str]]:
    if not temps:
        raise CadError(
            "E_PARAM_MISSING", "no fixed temperature", "select at least one reference face temperature", param="temps"
        )
    conductivity = _property(ctx.profile(material), "conductivity_w_per_m_k") / 1000
    grid = generate(ctx, ref, size)
    fixed = np.zeros(len(grid.xyz), bool)
    temp = np.zeros(len(grid.xyz))
    for selector, raw in temps.items():
        value = ctx.convert(raw, "degc", "temps")
        if value < -273.15:
            raise CadError("E_PARAM_RANGE", "temperature below absolute zero", "check temperature units", param="temps")
        nodes = np.unique(grid.faces[grid.select(ctx, selector)])
        if np.any(fixed[nodes] & (np.abs(temp[nodes] - value) > 1e-8)):
            raise CadError(
                "E_PARAM_CONFLICT",
                "a shared node has two different temperatures",
                "use disjoint faces for unequal temperatures",
                param="temps",
            )
        fixed[nodes] = True
        temp[nodes] = value
    load = np.zeros(len(temp))
    for entry in flux:
        if set(entry) not in ({"at", "w"}, {"at", "w_per_mm2"}) or not isinstance(entry["at"], str):
            raise CadError("E_PARAM_TYPE", "invalid flux", "pass at and either w or w_per_mm2", param="flux")
        faces = grid.select(ctx, entry["at"])
        weights, _ = fem.boundary_weights(grid, faces)
        density = (
            ctx.convert(entry["w"], "w", "flux") / weights.sum()
            if "w" in entry
            else ctx.convert(entry["w_per_mm2"], "w_per_mm2", "flux")
        )
        np.add.at(load, grid.faces[faces], density * weights)
    ctx.progress(0.4, "assembling the conductivity matrix")
    k, vol = fem.stiffness(ctx, grid)
    data = _metadata(grid, vol)
    k *= conductivity
    free = ~fixed
    if free.any():
        matrix = k[free][:, free]
        temp[free] = _factor(matrix).solve((load - k @ temp)[free])
    react = k @ temp - load
    imbalance = abs(float(react[fixed].sum() + load.sum()))
    scale = max(1.0, float(np.abs(react[fixed]).sum()), float(np.abs(load).sum()))
    residual = max(imbalance, float(np.linalg.norm(react[free]))) / scale
    if not np.isfinite(temp).all() or not residual <= 1e-7:
        raise CadError("E_GEOM_OP_FAILED", "the thermal balance failed", _FIX)
    if temp.min() < -273.15 - 1e-6:
        raise CadError(
            "E_PARAM_RANGE",
            "the solved field falls below absolute zero",
            "review the imposed cooling flux",
            param="flux",
        )
    sinks = sum(max(0.0, -float(react[fixed & (temp == value)].sum())) for value in np.unique(temp[fixed]))
    sinks += float(np.maximum(-load, 0).sum())
    data.update(
        heat_flow_w=sinks if sinks > 1e-10 else 0.0,
        max_temp_degc=float(temp.max()),
        min_temp_degc=float(temp.min()),
        residual_ratio=residual,
        applied_heat_w=float(load.sum()),
        reaction_heat_w=float(react[fixed].sum()),
    )
    return data, _field(ctx, grid, temperature_degc=temp, heat_input_w=load, fixed=fixed)
