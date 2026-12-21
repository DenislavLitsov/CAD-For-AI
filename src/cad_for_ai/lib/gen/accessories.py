"""Cable retention, grid storage and bored grip geometry for local printing."""

from __future__ import annotations

import math
from typing import Any

import manifold3d as m3d
import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.names import NameTable


def _check(out: MeshModel) -> float:
    if out.bodies() != 1 or out.volume_mm3() <= 0:
        raise CadError(
            "E_GEOM_OP_FAILED", "the generator produced disconnected geometry", "check wall and bore dimensions"
        )
    return out.volume_mm3()


def clip(feature: str, cable: float, wall: float, width: float, clearance: float) -> tuple[MeshModel, dict[str, Any]]:
    """Extrude a split annulus along Y. The lip gap widens towards the cable entry."""
    if width < 2.0 or min(wall, cable) < 0.1 or clearance > cable / 2:
        raise CadError(
            "E_PARAM_RANGE",
            "the clip dimensions leave no usable mounting foot or throat",
            "use width_mm >= 2, cable and wall >= 0.1 mm, clearance at most half the cable diameter",
        )
    inner = cable / 2 + clearance
    outer = inner + wall
    gap = cable * 0.8
    # Keep the inner arc just outside the design circle. The chord midpoints
    # touch that circle and the two terminal vertices set the exact opening.
    n = 192
    radius = inner
    for _ in range(4):
        half_step = (math.pi + 2 * math.acos(gap / (2 * radius))) / (2 * n)
        radius = inner / math.cos(half_step)
    end = math.acos(gap / (2 * radius))
    tip = math.acos((gap / 2 + 0.65 * wall) / outer)
    start_outer = math.pi - tip
    angles = np.linspace(start_outer, math.tau + tip, n + 1)
    inner_angles = np.linspace(math.tau + end, math.pi - end, n + 1)
    profile = np.vstack(
        (
            outer * np.column_stack((np.cos(angles), np.sin(angles))),
            radius * np.column_stack((np.cos(inner_angles), np.sin(inner_angles))),
        )
    )
    foot_h = max(1.5, wall)
    height = outer + foot_h - 0.65 * wall
    ring = m3d.CrossSection([profile]).extrude(width).rotate((90, 0, 0)).translate((0, width / 2, height))
    diameter = min(3.4, width * 0.48)
    extra = max(1.2, 0.5 * diameter)
    hole = outer + diameter / 2 + extra
    x0 = -outer * 0.75
    x1 = hole + diameter / 2 + extra
    foot = m3d.Manifold.cube((x1 - x0, width, foot_h)).translate((x0, -width / 2, 0))
    bore_r = diameter / (2 * math.cos(math.pi / 96))
    bore = m3d.Manifold.cylinder(foot_h + 2, bore_r, bore_r, 96).translate((hole, 0, -1))

    def mesh(m: Any, role: str) -> MeshModel:
        return MeshModel.from_manifold(m, feature=feature, role=role)

    body = mesh(ring, "ring").boolean(mesh(foot, "foot"), "union", feature=feature)
    out = body.boolean(mesh(bore, "mount"), "cut", feature=feature)
    return out, {
        "inner_d_mm": 2 * inner,
        "opening_mm": gap,
        "volume_mm3": _check(out),
        "mount_d_mm": diameter,
        "mount_center_mm": [hole, 0.0, 0.0],
    }


def _rounded(x: float, y: float, r: float) -> Any:
    return m3d.CrossSection.square((x - 2 * r, y - 2 * r), center=True).offset(r, m3d.JoinType.Round, 2.0, 48)


def grid_bin(
    feature: str, nx: int, ny: int, nz: int, pitch: float, unit: float, play: float
) -> tuple[MeshModel, dict[str, Any]]:
    """Each locating foot has an inset bottom and a sloped lead-in up to the bin floor."""
    if min(nx, ny, nz) < 1:
        raise CadError("E_PARAM_RANGE", "grid counts must be positive", "pass at least one unit per axis")
    if nx * ny > 400 or nz > 1000:
        raise CadError("E_TOO_LARGE", "grid exceeds 400 feet or 1000 height units", "reduce the number of grid cells")
    w = min(1.6, pitch / 15)
    x, y, z = nx * pitch - play, ny * pitch - play, nz * unit
    foot_h = min(2.4, unit * 0.32)
    floor = foot_h + w
    if pitch < 8 or pitch - play < 6 * w or z <= floor + w or unit < 2:
        raise CadError(
            "E_PARAM_RANGE",
            "the pitch, play and height leave no usable cavity",
            "increase grid_mm, units_z or height_unit_mm, or reduce clearance_mm",
        )
    r = min(pitch / 10.0, 2 * w)
    shell = _rounded(x, y, r).extrude(z - foot_h).translate((0, 0, foot_h))
    inside = _rounded(x - 2 * w, y - 2 * w, r - w).extrude(z - floor + w).translate((0, 0, floor))
    body = MeshModel.from_manifold(shell, feature=feature, role="outside")
    tool = MeshModel.from_manifold(inside, feature=feature, role="inside")
    body = body.boolean(tool, "cut", feature=feature)
    top = pitch - play - 1.5 * w
    bottom = top - 2 * min(foot_h * 0.7, w)
    pad = _rounded(bottom, bottom, min(w, bottom / 4)).extrude(foot_h + 0.1, scale_top=(top / bottom, top / bottom))
    feet = [
        pad.translate(((i - (nx - 1) / 2) * pitch, (j - (ny - 1) / 2) * pitch, 0)) for i in range(nx) for j in range(ny)
    ]
    supports = m3d.Manifold.batch_boolean(feet, m3d.OpType.Add)
    out = body.boolean(MeshModel.from_manifold(supports, feature=feature, role="feet"), "union", feature=feature)
    return out, {
        "outer_mm": [x, y, z],
        "inner_mm": [x - 2 * w, y - 2 * w, z - floor],
        "wall_mm": w,
        "feet": nx * ny,
        "volume_mm3": _check(out),
    }


def knob(feature: str, d: float, h: float, bore: float, grip: str) -> tuple[MeshModel, dict[str, Any]]:
    """Structured annular mesh. The knurl is a staggered lattice of diamond pyramids."""
    if bore >= d or min(h, bore) < 0.1:
        raise CadError(
            "E_PARAM_RANGE",
            "the through bore must leave a wall",
            "use shaft_d_mm below d_mm and at least 0.1 mm of height and bore",
            param="shaft_d_mm",
        )
    radius = d / 2
    if grip == "knurl":
        repeats = max(12, 2 * round(math.pi * d / 5))
        n = 2 * repeats
        rows = max(2, round(h / (math.pi * d / n)))
    elif grip == "flutes":
        repeats = max(8, 2 * round(math.pi * d / 9))
        n = 16 * repeats
        rows = 1
    else:
        repeats = 0
        n = 192
        rows = 1
    if n * (rows + 3) > 100_000:
        raise CadError("E_TOO_LARGE", "the requested grip needs too many facets", "use a smaller knob or grip=none")
    depth = 0.0 if not repeats else min(0.65, (d - bore) / 5, 0.25 * h, 0.22 * math.pi * d / repeats)
    inner = bore / (2 * math.cos(math.pi / n))
    wall = (radius - depth) * math.cos(math.pi / n) - inner
    if wall < 1e-4:
        raise CadError(
            "E_PARAM_RANGE",
            "the faceted grip intersects the shaft",
            "increase d_mm or reduce shaft_d_mm",
            param="shaft_d_mm",
        )
    angles = np.arange(n) * math.tau / n
    directions = np.column_stack([np.cos(angles), np.sin(angles)])

    def ring(r: Any, z: float) -> np.ndarray:
        return np.column_stack([directions * np.broadcast_to(r, (n,))[:, None], np.full(n, z)])

    rings = []
    for row in range(rows + 1):
        radius_at = radius - np.zeros(n)
        if grip == "flutes":
            radius_at -= depth * (1 - np.cos(repeats * angles)) / 2
        if grip == "knurl":
            radius_at -= depth * ((np.arange(n) + row) % 2)
        rings.append(ring(radius_at, h * row / rows))
    rings.extend([ring(inner, 0), ring(inner, h)])
    faces = []
    labels = []

    def pair(a: int, b: int, c: int, d: int, label: int, flip: bool = False) -> None:
        faces.extend(((a, b, d), (b, c, d)) if flip else ((a, b, c), (a, c, d)))
        labels.extend((label, label))

    bottom = (rows + 1) * n
    top = bottom + n
    for i in range(n):
        j = (i + 1) % n
        for row in range(rows):
            base = row * n
            # A valley-to-valley diagonal makes each raised tip a distinct diamond.
            pair(base + i, base + j, base + j + n, base + i + n, 1, grip == "knurl" and (i + row) % 2 == 0)
        pair(bottom + j, bottom + i, top + i, top + j, 2)
        pair(rows * n + i, rows * n + j, top + j, top + i, 3)
        pair(j, i, bottom + i, bottom + j, 4)
    table = NameTable({1: f"{feature}.grip", 2: f"{feature}.bore", 3: f"{feature}.top", 4: f"{feature}.bottom"})
    out = MeshModel.from_arrays(np.vstack(rings), np.asarray(faces), np.asarray(labels), table, feature=feature)
    return out, {
        "volume_mm3": _check(out),
        "bore_mm": bore,
        "repeats": repeats,
        "grip_depth_mm": depth,
        "min_wall_mm": wall,
    }
