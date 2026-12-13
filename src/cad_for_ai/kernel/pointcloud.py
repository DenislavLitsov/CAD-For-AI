"""Point-cloud kernel (section 4.10.3; numpy only): scans as float64 points with optional normals and colours."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.types import Vec3
from cad_for_ai.kernel.model import Model, read_npz, register_model_kind, write_npz

__all__ = ["PointCloudModel", "read_xyz"]


def _frozen(a: Any, cols: int | None) -> np.ndarray:
    arr = np.asarray(a, dtype=np.float64)
    arr = arr.reshape(-1, cols) if cols else arr.reshape(len(arr), -1)
    if arr.flags.writeable or not arr.flags.c_contiguous:
        arr = np.array(arr, dtype=np.float64, order="C", copy=True)
        arr.setflags(write=False)
    return arr


@dataclass(frozen=True, eq=False, kw_only=True)
class PointCloudModel(Model):
    """Points (n, 3) float64, optional normals (n, 3) and colours (n, 3 or 4)."""

    kind = "pointcloud"
    points: np.ndarray  # float64 (n, 3)
    normals: np.ndarray | None = None
    colors: np.ndarray | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        pts = _frozen(self.points, 3)
        if not np.isfinite(pts).all():
            raise CadError("E_MODEL_INVALID", "the point cloud has non-finite coordinates", "clean the scan file")
        object.__setattr__(self, "points", pts)
        if self.normals is not None:
            nrm = _frozen(self.normals, 3)
            if len(nrm) != len(pts):
                raise ValueError(f"{len(nrm)} normals for {len(pts)} points")
            object.__setattr__(self, "normals", nrm)
        if self.colors is not None:
            col = _frozen(self.colors, None)
            if len(col) != len(pts) or col.shape[1] not in (3, 4):
                raise ValueError("colors must have shape (n, 3) or (n, 4)")
            object.__setattr__(self, "colors", col)

    def __len__(self) -> int:
        return len(self.points)

    def version_hash(self) -> str:
        """sha256 over the canonical arrays + names + tags + intents + meta."""
        return self.hash_with(
            self.points,
            b"" if self.normals is None else self.normals,
            b"" if self.colors is None else self.colors,
        )

    def bbox(self) -> tuple[Vec3, Vec3]:
        """(min corner, max corner) in mm."""
        if len(self.points) == 0:
            raise CadError("E_GEOM_EMPTY", "the point cloud is empty", "load a non-empty scan")
        lo, hi = self.points.min(axis=0), self.points.max(axis=0)
        return (float(lo[0]), float(lo[1]), float(lo[2])), (float(hi[0]), float(hi[1]), float(hi[2]))

    def transform(self, m4: np.ndarray) -> PointCloudModel:
        """Apply a 4x4 affine transform to the points (normals rotated with the inverse transpose)."""
        a = np.asarray(m4, dtype=np.float64)
        if a.shape == (3, 4):
            a = np.vstack([a, [0.0, 0.0, 0.0, 1.0]])
        if a.shape != (4, 4):
            raise CadError("E_PARAM_TYPE", "the transform must be a 4x4 (or 3x4) matrix", "pass a 4x4 matrix")
        pts = self.points @ a[:3, :3].T + a[:3, 3]
        nrm = None
        if self.normals is not None:
            nrm = self.normals @ np.linalg.inv(a[:3, :3])
            lengths = np.linalg.norm(nrm, axis=1)
            nrm = nrm / np.where(lengths > 0, lengths, 1.0)[:, None]
        return self.evolve(points=pts, normals=nrm)  # type: ignore[return-value]

    def save(self, stem: Path) -> list[Path]:
        """<stem>.npz + <stem>.meta.json, atomic."""
        stem = Path(stem)
        arrays = {"points": self.points}
        if self.normals is not None:
            arrays["normals"] = self.normals
        if self.colors is not None:
            arrays["colors"] = self.colors
        npz = write_npz(stem.with_name(stem.name + ".npz"), arrays)
        return [npz, self.write_meta(stem, {"count": len(self.points)})]

    @classmethod
    def load(cls, stem: Path) -> PointCloudModel:
        """Read a point cloud written by save()."""
        stem = Path(stem)
        rec = cls.read_meta(stem)
        arr = read_npz(stem.with_name(stem.name + ".npz"))
        return cls(points=arr["points"], normals=arr.get("normals"), colors=arr.get("colors"), **cls.base_fields(rec))


def read_xyz(src: Path | bytes, *, scale: float = 1.0) -> PointCloudModel:
    """Read an XYZ or PTS point file (text; numbers separated by spaces, tabs, commas or semicolons; lines starting
    with # or // are comments; a PTS count line is skipped), coordinates multiplied by `scale`. Columns: x y z;
    x y z nx ny nz (unit normals) or x y z r g b; x y z nx ny nz r g b; PTS x y z intensity r g b. Colours above 1
    are read as 0..255 and divided by 255. WP-io registers the reader on this."""
    if isinstance(src, (bytes, bytearray, memoryview)):
        text = bytes(src).decode("utf-8", errors="replace")
    else:
        try:
            text = Path(src).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise CadError("E_MODEL_LOAD", f"cannot read {Path(src).name}: {exc.strerror}", "check the path") from exc
    rows: list[list[float]] = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith(("#", "//")):
            continue
        parts = s.replace(",", " ").replace(";", " ").split()
        try:
            values = [float(p) for p in parts]
        except ValueError as exc:
            raise CadError("E_MODEL_LOAD", f"unreadable point line {s[:40]!r}", "use numbers only") from exc
        if len(values) == 1 and not rows:
            continue  # PTS header: the point count
        rows.append(values)
    if not rows:
        raise CadError("E_MODEL_LOAD", "the point file holds no points", "check the file")
    widths = {len(r) for r in rows}
    if len(widths) != 1 or min(widths) < 3:
        raise CadError("E_MODEL_LOAD", f"point lines have {sorted(widths)} columns", "use one column layout")
    a = np.asarray(rows, dtype=np.float64)
    pts = a[:, :3] * float(scale)
    normals = colors = None
    width = a.shape[1]

    def _colours(c: np.ndarray) -> np.ndarray:
        return c / 255.0 if c.size and c.max() > 1.0 else c

    if width == 6:
        extra = a[:, 3:6]
        if np.allclose(np.linalg.norm(extra, axis=1), 1.0, atol=1e-3):
            normals = extra
        else:
            colors = _colours(extra)
    elif width == 7:  # PTS: x y z intensity r g b
        colors = _colours(a[:, 4:7])
    elif width >= 9:
        normals, colors = a[:, 3:6], _colours(a[:, 6:9])
    meta = {"format": "xyz", "columns": int(width), "scale_applied": float(scale)}
    return PointCloudModel(points=pts, normals=normals, colors=colors, meta=meta)


register_model_kind("pointcloud", PointCloudModel, ext="npz")
