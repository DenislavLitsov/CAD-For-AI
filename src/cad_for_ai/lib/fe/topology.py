"""Minimum-compliance voxel designs using SIMP and a filtered optimality update.

Supports and loaded boundary cells remain solid. An explicit connectivity pass
translates the relaxed densities to an integer cell budget, then a second
elastic analysis measures the compliance of those exact retained cells.
"""

from __future__ import annotations

import heapq
import io
import math
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Result
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.fe import loads as boundary
from cad_for_ai.lib.fe.elements import hex_ops
from cad_for_ai.lib.fe.grid import FeGrid, FeMesh, build_mesh, exposed_quads, model_grid
from cad_for_ai.lib.fe.materials import isotropic_d
from cad_for_ai.lib.fe.solve import equilibrium, reactions, solve

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx

_MAX_CELLS = 4096
_RETRY = "increase volume_ratio, reduce voxel_mm or choose smaller support and load faces"


def _conditions(
    ctx: Ctx, mesh: MeshModel, fem: FeMesh, fixtures: list[str], loads: list[dict]
) -> tuple[np.ndarray, ...]:
    quads = exposed_quads(fem)
    nodes = np.unique(quads.nodes)
    size = fem.grid.voxel_mm
    labels = boundary.label_quads(quads, boundary.surface_index(mesh, size / 2), 1.5 * size)
    mandatory = np.zeros(fem.n_el, bool)

    def select(ref: str) -> Any:
        selection = ctx.entities(ref, mesh)
        if selection.kind != "face" or (
            selection.model is not mesh and selection.model.version_hash() != mesh.version_hash()
        ):
            raise CadError(
                "E_PARAM_TYPE",
                "constraints must select design-space faces",
                "use a face name or faces(...) on the design space",
            )
        selection = boundary.resolve_target(ref, selection, fem, quads, labels, nodes, mesh)
        mandatory[quads.elem[selection.quads]] = True
        return selection

    if not loads or not fixtures:
        raise CadError(
            "E_PARAM_MISSING", "topology optimization needs both loads and supports", "choose load and support faces"
        )
    records = []
    for load in loads:
        if "faces" in load and "at" in load:
            raise CadError("E_PARAM_CONFLICT", "duplicate load selectors", "use only faces in each load", param="loads")
        records.append({("at" if key == "faces" else key): value for key, value in load.items()})
    fixed = boundary.apply_fixtures(fem, [(select(ref), "xyz") for ref in fixtures])
    force = boundary.apply_loads(fem, quads, [(select(load.at), load) for load in boundary.parse_loads(records)])
    if not np.any(force[~fixed]) or not np.isfinite(force).all():
        raise CadError(
            "E_PARAM_CONFLICT",
            "no effective load on free cells",
            "choose a nonzero load away from the fixture",
            param="loads",
        )
    exterior = np.zeros((fem.n_el, 6), int)
    exterior[quads.elem, quads.direction] = labels
    return fixed, force, mandatory, exterior


class System:
    """Precompute the element-to-global scatter for many related equilibrium systems."""

    def __init__(self, fem: FeMesh, ke: np.ndarray, fixed: np.ndarray, force: np.ndarray):
        self.fem = fem
        self.ke = ke
        self.fixed = fixed
        self.force = force
        self.dofs = (3 * fem.conn[:, :, None] + np.arange(3)).reshape(-1, 24).astype(np.int32)
        nz = np.flatnonzero(ke.ravel())
        self.rows = self.dofs[:, nz // 24].ravel()
        self.cols = self.dofs[:, nz % 24].ravel()
        self.values = ke.ravel()[nz]

    def response(self, scale: np.ndarray) -> tuple[float, np.ndarray, np.ndarray]:
        from scipy.sparse import coo_matrix

        values = (scale[:, None] * self.values).ravel()
        k = coo_matrix((values, (self.rows, self.cols)), shape=(self.fem.dofs, self.fem.dofs)).tocsr()
        k.eliminate_zeros()
        # Isolated nodes of removed cells carry no force and have no equations.
        inactive = k.diagonal() == 0
        if np.any(self.force[inactive] != 0):
            raise CadError("E_GEOM_OP_FAILED", "a load was detached", _RETRY)
        fixed = self.fixed | inactive
        sol = solve(k, self.force, fixed, direct_max_dofs=30000)
        if not sol.converged or not np.isfinite(sol.u).all():
            raise CadError("E_GEOM_OP_FAILED", "the topology equilibrium did not converge", _RETRY)
        reaction = reactions(k, sol.u, self.force, fixed)
        if equilibrium(self.fem.node_xyz, self.force, reaction).worst > 1e-5:
            raise CadError("E_GEOM_OP_FAILED", "the optimized load path is out of equilibrium", _RETRY)
        u = sol.u[self.dofs]
        energy = np.maximum(0, np.sum((u @ self.ke) * u, axis=1))
        compliance = float(self.force @ sol.u) / 1000
        if not compliance > 0 or not math.isfinite(compliance):
            raise CadError("E_GEOM_OP_FAILED", "non-positive structural compliance", _RETRY)
        return compliance, energy, sol.u


def _filter(fem: FeMesh) -> Any:
    from scipy.sparse import diags
    from scipy.spatial import cKDTree

    tree = cKDTree(fem.elem_ijk)
    matrix = tree.sparse_distance_matrix(tree, 1.5, output_type="coo_matrix")
    matrix.data = 1.5 - matrix.data
    return (diags(1 / np.asarray(matrix.sum(axis=1)).ravel()) @ matrix).tocsr()


def _update(x: np.ndarray, sensitivity: np.ndarray, frozen: np.ndarray, target: int) -> np.ndarray:
    """Solve the volume multiplier by bisection. Limit one density change to 0.2."""
    gradient = sensitivity / max(float(sensitivity.max()), 1e-30)
    gradient = np.maximum(gradient, 1e-16)
    lower = 1e-20
    upper = 1e8
    for _ in range(64):
        penalty = math.sqrt(lower * upper)
        proposal = np.clip(x * np.sqrt(gradient / penalty), np.maximum(0.001, x - 0.2), np.minimum(1, x + 0.2))
        proposal[frozen] = 1.0
        if proposal.sum() > target:
            lower = penalty
        else:
            upper = penalty
    return proposal


def _valid_stars() -> np.ndarray:
    """A voxel surface must be a disk at each boundary vertex.

    The eight incident cells have a three-bit local corner number. Reject
    diagonal contacts around any edge and opposite octants that touch only
    at the central point, for either solid or void.
    """
    codes = np.arange(256)
    present = (codes[:, None] >> np.arange(8)) & 1
    valid = np.ones(256, bool)
    for axis in (1, 2, 4):
        for side in (0, axis):
            a, b, c, d = present[:, (np.arange(8) & axis) == side].T
            valid &= ~((a == d) & (b == c) & (a != b))
    for corner in range(4):
        pair = (1 << corner) | (1 << (7 - corner))
        valid[[pair, 255 - pair]] = False
    return valid


def _connected(fem: FeMesh, x: np.ndarray, frozen: np.ndarray, count: int) -> np.ndarray:
    """Connect preserved groups by density-weighted paths, then grow into high-density neighbours."""
    from scipy.ndimage import label
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import dijkstra

    occ = np.zeros_like(fem.grid.occ)
    occ[tuple(fem.elem_ijk[frozen].T)] = True
    groups, clusters = label(occ)
    if clusters > 128:
        raise CadError("E_TOO_LARGE", "too many separate protected zones", "combine faces into fewer groups")
    owners = groups[tuple(fem.elem_ijk.T)]
    padded = np.pad(fem.vox_el, 1, constant_values=-1)
    ids = fem.elem_ijk + 1
    adjacent = []
    for direction in np.vstack((np.eye(3, dtype=int), -np.eye(3, dtype=int))):
        adjacent.append(padded[tuple((ids + direction).T)])
    adj = np.asarray(adjacent).T
    u, side = np.where(adj >= 0)
    v = adj[u, side]
    weights = 0.05 + np.square(1.0 - (x[u] + x[v]) / 2).round(9)
    graph = csr_matrix((weights, (u, v)), shape=(len(x), len(x)))
    keep = owners == 1
    while (frozen & ~keep).any():
        distances, previous, _ = dijkstra(graph, indices=np.flatnonzero(keep), min_only=True, return_predecessors=True)
        p = int(np.argmin(np.where(frozen & ~keep, distances, np.inf)))
        if not np.isfinite(distances[p]) or not frozen[p] or keep[p]:
            raise CadError("E_GEOM_OP_FAILED", "the protected regions are not connected in the design space", _RETRY)
        group = owners[p]
        while p >= 0 and not keep[p]:
            keep[p] = True
            p = int(previous[p])
        keep |= owners == group
    if keep.sum() > count:
        raise CadError("E_PARAM_RANGE", "target cannot connect the protected regions", _RETRY, param="volume_ratio")
    # Each bit records the local corner used by one incident element.
    # This representation lets us check the eight affected vertices before
    # adding a cell. Check the initial bridges as well as the final shape.
    bits = 1 << np.arange(8)
    stars = np.bincount(fem.conn[keep].ravel(), weights=np.tile(bits, int(keep.sum())), minlength=fem.n_nodes).astype(
        int
    )
    valid = _valid_stars()
    incident = np.full((fem.n_nodes, 8), -1, int)
    incident[fem.conn, np.arange(8)] = np.arange(fem.n_el)[:, None]
    queue = []
    queued = keep.copy()

    def enqueue(j: int) -> None:
        if j >= 0 and not queued[j]:
            repairs = np.count_nonzero(~valid[stars[fem.conn[j]]])
            heapq.heappush(queue, (-int(repairs), -round(float(x[j]), 9), int(j)))
            queued[j] = True

    for p in np.flatnonzero(keep):
        for j in adj[p]:
            enqueue(j)
    needed = count - int(keep.sum())
    blocked = np.zeros(fem.n_el, bool)
    while needed and queue:
        _, _, i = heapq.heappop(queue)
        nodes = fem.conn[i]
        before = stars[nodes]
        after = before | bits
        if np.any(valid[before] & ~valid[after]):
            blocked[i] = True
            queued[i] = False
            continue
        stars[nodes] = after
        keep[i] = True
        blocked[i] = False
        needed -= 1
        for j in adj[i]:
            enqueue(j)
        # Revisit blocked candidates only if their local star changed.
        affected = incident[nodes].ravel()
        for j in affected[blocked[affected]]:
            enqueue(j)
    if needed or not valid[stars].all():
        raise CadError("E_GEOM_OP_FAILED", "no connected manifold projection at this cell budget", _RETRY)
    return keep


def _mesh(fem: FeMesh, keep: np.ndarray, feature: str, source: MeshModel, exterior: np.ndarray) -> MeshModel:
    occ = np.zeros_like(fem.grid.occ)
    occ[tuple(fem.elem_ijk[keep].T)] = True
    solid = build_mesh(FeGrid(fem.grid.origin_mm, fem.grid.voxel_mm, occ))
    faces = exposed_quads(solid)
    ids = faces.nodes[:, [0, 1, 3, 2]]
    q = solid.node_xyz[ids]
    inward = np.einsum("ij,ij->i", np.cross(q[:, 1] - q[:, 0], q[:, 2] - q[:, 0]), faces.normal) < 0
    ids[inward] = ids[inward, ::-1]
    tris = np.vstack([ids[:, [0, 1, 2]], ids[:, [0, 2, 3]]])
    original_cells = fem.vox_el[tuple(solid.elem_ijk.T)]
    labels = exterior[original_cells[faces.elem], faces.direction]
    names = source.names.copy()
    for i, side in enumerate(("-x", "+x", "-y", "+y", "-z", "+z")):
        mask = (labels <= 0) & (faces.direction == i)
        if mask.any():
            label = names.next_label()
            labels[mask] = label
            names.add(f"{feature}.cut[{side}]", [label])
    try:
        out = MeshModel.from_arrays(
            solid.node_xyz, tris, np.tile(labels, 2), names.subset(np.unique(labels)), feature=feature
        )
    except CadError as err:
        raise CadError("E_GEOM_OP_FAILED", "the projected topology has non-manifold contacts", _RETRY) from err
    if out.bodies() != 1 or not math.isclose(out.volume_mm3(), float(keep.sum()) * fem.grid.voxel_mm**3, rel_tol=1e-7):
        raise CadError("E_GEOM_OP_FAILED", "the surface does not represent the retained cells", _RETRY)
    return out


def topology(
    ctx: Ctx,
    ref: Any,
    fixtures: list[str],
    loads: list[dict],
    ratio: float,
    material: str,
    voxel: float | None,
    iterations: int,
) -> Result:
    if not 0 < ratio <= 1 or not 1 <= iterations <= 100:
        raise CadError(
            "E_PARAM_RANGE",
            "invalid volume fraction or iteration count",
            "use 0 < volume_ratio <= 1 and 1 to 100 updates",
        )
    mesh = ctx.load(ref, "mesh")
    if mesh.bodies() != 1:
        raise CadError(
            "E_MODEL_INVALID", "the design space must be connected", "join the bodies or optimize one at a time"
        )
    span = np.ptp(np.asarray(mesh.bbox()), axis=0)
    volume = mesh.volume_mm3()
    h = float(voxel or max(float(span.min()) / 4, (volume / 1800) ** (1 / 3)))
    if h < 1e-8 or np.prod(np.ceil(span / h)) > 100000 or volume / h**3 > _MAX_CELLS * 1.1:
        raise CadError("E_TOO_LARGE", "the proposed topology grid is too large", "increase voxel_mm", param="voxel_mm")
    grid = model_grid(mesh, h)
    count = int(grid.occ.sum())
    if count > _MAX_CELLS:
        raise CadError("E_TOO_LARGE", f"more than {_MAX_CELLS} design cells", "increase voxel_mm", param="voxel_mm")
    if count < 8 or not math.isclose(count * h**3, volume, rel_tol=0.15):
        raise CadError(
            "E_PARAM_RANGE", "the grid does not resolve the design volume", "use smaller voxel_mm", param="voxel_mm"
        )
    fem = build_mesh(grid)
    if fem.n_comp != 1:
        raise CadError(
            "E_GEOM_OP_FAILED",
            "the grid disconnects regions of the input",
            "resolve thin connections with smaller cells",
        )
    fixed, force, frozen, exterior = _conditions(ctx, mesh, fem, fixtures, loads)
    total = int(frozen.sum())
    target = min(count, round(volume * ratio / h**3))
    if target <= total and target < count:
        raise CadError(
            "E_PARAM_RANGE", "requested fraction leaves no material for a load path", _RETRY, param="volume_ratio"
        )
    material_record = ctx.profile(material)
    e, nu = material_record.get("e_mpa"), material_record.get("poisson_ratio")
    if type(e) not in (int, float) or not e > 0 or type(nu) not in (int, float) or not -1 < nu < 0.5:
        raise CadError(
            "E_PROFILE_INVALID", "the material needs e_mpa and poisson_ratio", "supply an elastic material profile"
        )
    system = System(fem, hex_ops(isotropic_d(e, nu)).ke * h, fixed, force)
    initial, _, _ = system.response(np.ones(count))
    density = np.ones(count)
    if target < count:
        density[~frozen] = (target - total) / (count - total)
    smoothing = _filter(fem)
    history = []
    candidates = {}
    converged = target == count
    for i in range(iterations if target < count else 0):
        ctx.progress(0.05 + 0.85 * i / iterations, f"optimizing volume {i + 1}/{iterations}")
        work, energy, _ = system.response(1e-5 + (1 - 1e-5) * density**3)
        grad = 3 * (1 - 1e-5) * density**2 * energy
        filtered = (smoothing @ (density * grad)) / np.maximum(density, 1e-3)
        update = _update(density, filtered, frozen, target)
        change = float(np.max(np.abs(update - density)))
        history.append([i + 1, work, float(density.mean()), change])
        density = update
        if (i + 1) % 10 == 0:
            candidates[i + 1] = density.copy()
        if change < 0.01:
            converged = True
            break
    ctx.progress(0.92, "connecting and checking retained material")
    # A converged continuous density field can lose thin struts when
    # discretised. Compare only connected solids at the same material budget.
    candidates[len(history)] = density
    best = None
    for step, candidate in candidates.items():
        ctx.check_cancel()
        try:
            retained = _connected(fem, candidate, frozen, target)
            solid = _mesh(fem, retained, ctx.feature, mesh, exterior)
            work, _, movement = system.response(retained.astype(float))
        except CadError as err:
            if err.code not in ("E_GEOM_OP_FAILED", "E_PARAM_RANGE"):
                raise
            if step == len(history) and best is None:
                raise
            continue
        if best is None or work < best[0]:
            best = (work, solid, movement, step, retained, candidate)
    final, out, u, chosen, keep, density = best
    if final < initial * (1 - 1e-6):
        raise CadError("E_GEOM_OP_FAILED", "removing material unexpectedly increased stiffness", _RETRY)
    buffer = io.BytesIO()
    np.savez_compressed(
        buffer,
        origin_mm=grid.origin_mm,
        voxel_mm=h,
        cells=fem.elem_ijk,
        density=density,
        kept=keep,
        protected=frozen,
        nodes_mm=fem.node_xyz,
        displacement_mm=u.reshape(-1, 3),
    )
    if abs(out.volume_mm3() / volume - ratio) > 0.5 * h**3 / volume + 1e-8:
        ctx.warn(
            "W_ESTIMATE",
            "the grid contains less material than the requested budget. Check volume_ratio or decrease voxel_mm",
        )
    if not converged:
        ctx.warn("W_ESTIMATE", "iteration limit reached before the largest density change fell below 0.01")
    return Result(
        data={
            "volume_ratio": out.volume_mm3() / volume,
            "target_ratio": ratio,
            "compliance_j": final,
            "initial_compliance_j": initial,
            "voxel_mm": h,
            "cells": count,
            "kept_cells": target,
            "preserved_cells": total,
            "iterations": len(history),
            "selected_iteration": chosen,
            "converged": converged,
            "history": {"cols": ["iteration", "compliance_j", "density_ratio", "max_change"], "rows": history},
        },
        models={"out": out},
        files={"distribution": ctx.artifact("distribution", buffer.getvalue(), "npz")},
        method="simp",
        accuracy={"voxel_mm": h},
    )
