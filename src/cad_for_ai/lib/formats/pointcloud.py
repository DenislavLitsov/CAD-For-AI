"""Point-cloud files (section 8.2): XYZ and PTS text through kernel.pointcloud.read_xyz (numpy only), written with
numpy; PLY point clouds are read by lib.formats.meshfmt (a PLY without faces) and written here through trimesh.

XYZ columns: x y z, x y z nx ny nz, x y z r g b or x y z nx ny nz r g b (colours 0..255 on write). PTS: a count line,
then x y z (+ intensity r g b). No units: units= is honoured, else settings.unitless_files with W_UNITS_ASSUMED.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import reader, writer
from cad_for_ai.kernel.model import atomic_write_bytes
from cad_for_ai.lib.formats import sidecar

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.model import Model
    from cad_for_ai.kernel.pointcloud import PointCloudModel

__all__ = ["info_points", "read_pts", "read_xyz", "write_ply_points", "write_pts", "write_xyz"]


def _read(path: Path, fmt: str, units: str | None, ctx: Ctx | None) -> Model:
    from cad_for_ai.kernel.pointcloud import read_xyz as kernel_read
    from cad_for_ai.lib.formats.meshfmt import provenance

    path = Path(path)
    name = sidecar.display_name(path)
    u = sidecar.resolve_units(units, ctx=ctx)
    sidecar.warn_assumed(ctx, name, u)
    cloud = kernel_read(path, scale=u.scale)
    meta = {
        "format": fmt,
        "source": name,
        "units_source": u.source,
        "scale_applied": float(u.scale),
        "columns": int(cloud.meta.get("columns", 3)),
    }
    return cloud.evolve(meta=meta, provenance=provenance(fmt, u))


@reader("xyz", exts=(".xyz",), produces=("pointcloud",), units="none")
def read_xyz(path: Path, *, units: str | None = None, ctx: Ctx | None = None, **opts: Any) -> Model:
    """XYZ text point cloud: x y z [nx ny nz] [r g b] per line."""
    return _read(path, "xyz", units, ctx)


@reader("pts", exts=(".pts",), produces=("pointcloud",), units="none")
def read_pts(path: Path, *, units: str | None = None, ctx: Ctx | None = None, **opts: Any) -> Model:
    """PTS text point cloud: a count line, then x y z [intensity r g b]."""
    return _read(path, "pts", units, ctx)


def _cloud(model: Model) -> PointCloudModel:
    if model.kind != "pointcloud":
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"XYZ and PTS files hold point clouds, not a {model.kind}",
            "write meshes as STL, 3MF, OBJ, PLY or GLB",
        )
    return model  # type: ignore[return-value]


def _rows(cloud: PointCloudModel, scale: float, *, normals: bool, pts_layout: bool) -> list[np.ndarray]:
    cols = [np.char.mod("%.10g", np.asarray(cloud.points, dtype=np.float64) * scale + 0.0)]
    if normals and cloud.normals is not None:
        cols.append(np.char.mod("%.7g", np.asarray(cloud.normals, dtype=np.float64) + 0.0))
    if cloud.colors is not None:
        rgb = np.clip(np.round(np.asarray(cloud.colors, dtype=np.float64)[:, :3] * 255.0), 0, 255).astype(int)
        if pts_layout:
            cols.append(np.full((len(rgb), 1), "0"))
        cols.append(rgb.astype(str))
    return cols


def _write_text(model: Model, path: Path, units: str, *, pts: bool) -> dict[str, Any]:
    cloud = _cloud(model)
    scale = 1.0 / sidecar.UNIT_MM[units]
    cols = _rows(cloud, scale, normals=not pts, pts_layout=pts)
    table = np.hstack(cols) if len(cloud.points) else np.zeros((0, 3), dtype=str)
    lines = [" ".join(row) for row in table.tolist()]
    if pts:
        lines.insert(0, str(len(cloud.points)))
    data = ("\n".join(lines) + "\n").encode("ascii")
    atomic_write_bytes(Path(path), data)
    return {"bytes": len(data), "entities": len(cloud.points), "sidecar": None}


@writer("xyz", exts=(".xyz",), accepts=("pointcloud",))
def write_xyz(
    model: Model,
    path: Path,
    *,
    units: str = "mm",
    tol_mm: float = 0.01,
    angle_deg: float = 2.0,
    ctx: Ctx | None = None,
    **opts: Any,
) -> dict[str, Any]:
    """XYZ text: x y z [nx ny nz] [r g b] (colours 0..255), 10 significant digits."""
    return _write_text(model, path, units, pts=False)


@writer("pts", exts=(".pts",), accepts=("pointcloud",))
def write_pts(
    model: Model,
    path: Path,
    *,
    units: str = "mm",
    tol_mm: float = 0.01,
    angle_deg: float = 2.0,
    ctx: Ctx | None = None,
    **opts: Any,
) -> dict[str, Any]:
    """PTS text: a count line, then x y z [0 r g b] (normals are not part of PTS)."""
    if ctx is not None and _cloud(model).normals is not None:
        ctx.warn("W_ATTRIBUTES_LOST", "PTS files cannot store normals", lost=["normals"])
    return _write_text(model, path, units, pts=True)


def write_ply_points(model: Model, path: Path, *, units: str, binary: bool) -> dict[str, Any]:
    """A PLY point cloud (vertices and colours, no faces) through trimesh."""
    import trimesh

    cloud = _cloud(model)
    scale = 1.0 / sidecar.UNIT_MM[units]
    colours = None
    if cloud.colors is not None:
        c = np.asarray(cloud.colors, dtype=np.float64)
        if c.shape[1] == 3:
            c = np.hstack([c, np.ones((len(c), 1))])
        colours = np.clip(np.round(c * 255.0), 0, 255).astype(np.uint8)
    pc = trimesh.PointCloud(np.asarray(cloud.points, dtype=np.float64) * scale, colors=colours)
    data = trimesh.exchange.ply.export_ply(pc, encoding="binary" if binary else "ascii")
    atomic_write_bytes(Path(path), data)
    return {"bytes": len(data), "entities": len(cloud.points)}


def info_points(path: Path) -> dict[str, Any]:
    """io.info of an XYZ/PTS file: the number of point lines, i.e. lines that start with at least three numbers (a
    PTS count line and text lines are not points)."""
    count = 0
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            fields = line.replace(",", " ").replace(";", " ").split()
            if len(fields) < 3:
                continue
            try:
                float(fields[0]) + float(fields[1]) + float(fields[2])
            except ValueError:
                continue
            count += 1
    return {"points": count, "units_declared": None}
