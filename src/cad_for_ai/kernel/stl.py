"""STL reading and writing (sections 2.7 and 8.2) with numpy only, never trimesh: binary through numpy.frombuffer,
ASCII through a regex parser, welded with Mesh64(...).merge(). WP-io registers the STL reader and writer on these.

STL has no units: the caller applies `scale` (units= or mm with W_UNITS_ASSUMED). Triangles are float32 in the file
and float64 in memory; writing warns (W_LOW_RESOLUTION) when float32 would lose more than 0.001 mm.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel import guards
from cad_for_ai.kernel.model import atomic_write_bytes

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.surface import SurfaceModel

__all__ = ["FLOAT32_LOSS_MM", "parse_stl", "read_stl", "write_stl"]

FLOAT32_LOSS_MM = 0.001
_RECORD = np.dtype([("normal", "<f4", (3,)), ("v", "<f4", (3, 3)), ("attr", "<u2")])
_VERTEX_RE = re.compile(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", re.IGNORECASE)
_HEADER = b"binary STL written by cad-for-ai"
_LOAD_FIX = "check that the file is a complete binary or ASCII STL"


def parse_stl(data: bytes) -> tuple[np.ndarray, bool]:
    """The triangle corners of an STL as float64 (m, 3, 3) and whether the file was binary."""
    if len(data) >= 84:
        n = int(np.frombuffer(data, dtype="<u4", count=1, offset=80)[0])
        if len(data) == 84 + 50 * n:
            rec = np.frombuffer(data, dtype=_RECORD, count=n, offset=84)
            return rec["v"].astype(np.float64), True
    head = data[:1024].lstrip()
    if head[:5].lower() == b"solid":
        found = _VERTEX_RE.findall(data)
        if len(found) % 3:
            raise CadError("E_MODEL_LOAD", f"ASCII STL with {len(found)} vertices (not a multiple of 3)", _LOAD_FIX)
        try:
            v = np.array(found, dtype=np.float64)
        except ValueError as exc:
            raise CadError("E_MODEL_LOAD", f"ASCII STL with an unreadable number ({exc})", _LOAD_FIX) from exc
        return v.reshape(-1, 3, 3), False
    raise CadError(
        "E_MODEL_LOAD",
        f"not an STL: {len(data)} bytes, neither a binary size (84 + 50 n) nor an ASCII 'solid' header",
        _LOAD_FIX,
    )


def read_stl(src: Path | bytes, *, scale: float = 1.0) -> MeshModel | SurfaceModel:
    """Read a binary or ASCII STL file or its bytes, coordinates multiplied by `scale`: a MeshModel when the welded
    triangles form a closed manifold (its bodies put right: SurfaceModel.to_mesh), else a SurfaceModel. Triangles are
    unlabelled (0); io.read restores names from a sidecar or segments them (kernel.segment)."""
    from cad_for_ai.kernel.surface import SurfaceModel

    name = "the STL"
    if isinstance(src, (bytes, bytearray, memoryview)):
        data = bytes(src)
    else:
        name = Path(src).name
        try:
            data = Path(src).read_bytes()
        except OSError as exc:
            raise CadError("E_MODEL_LOAD", f"cannot read {Path(src).name}: {exc.strerror}", _LOAD_FIX) from exc
    corners, binary = parse_stl(data)
    if len(corners) == 0:
        raise CadError("E_MODEL_LOAD", "the STL holds no triangles", _LOAD_FIX)
    pts = corners.reshape(-1, 3) * float(scale)
    if not np.isfinite(pts).all():
        raise CadError("E_MODEL_LOAD", "the STL has non-finite coordinates", _LOAD_FIX)
    verts, inv = np.unique(pts, axis=0, return_inverse=True)
    tris = inv.reshape(-1, 3).astype(np.uint32)
    meta = {"format": "stl", "stl_binary": binary, "scale_applied": float(scale)}
    surface = SurfaceModel(verts=verts, tris=tris, meta=meta)
    try:
        return surface.to_mesh(name=name)
    except CadError as exc:
        if exc.code not in ("E_MODEL_INVALID", "E_GEOM_EMPTY"):
            raise
    return surface


def write_stl(
    model: MeshModel | SurfaceModel, path: Path, *, binary: bool = True, scale: float = 1.0, ctx: Ctx | None = None
) -> int:
    """Write an STL (binary by default) and return the bytes written; warns through ctx when float32 would lose
    more than 0.001 mm."""
    if hasattr(model, "arrays"):
        verts, tris, _ = model.arrays()  # type: ignore[union-attr]
    else:
        verts, tris = model.verts, model.tris  # type: ignore[union-attr]
    corners = np.asarray(verts, dtype=np.float64)[np.asarray(tris, dtype=np.int64)] * float(scale)
    c32 = corners.astype(np.float32)
    if len(corners):
        loss_mm = float(np.abs(c32.astype(np.float64) - corners).max()) / abs(float(scale))
        if loss_mm > FLOAT32_LOSS_MM:
            guards.warn(
                "W_LOW_RESOLUTION",
                f"STL float32 coordinates move vertices by up to {loss_mm:.4g} mm",
                ctx=ctx,
                loss_mm=loss_mm,
            )
    cr = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    norm = np.linalg.norm(cr, axis=1)
    normals = (cr / np.where(norm > 0, norm, 1.0)[:, None]).astype(np.float32)
    if binary:
        rec = np.zeros(len(corners), dtype=_RECORD)
        rec["normal"] = normals
        rec["v"] = c32
        data = _HEADER.ljust(80, b" ") + np.uint32(len(corners)).tobytes() + rec.tobytes()
    else:
        lines = ["solid cadforai"]
        for n, tri in zip(normals.tolist(), c32.tolist()):
            lines.append(f"facet normal {n[0]:.9g} {n[1]:.9g} {n[2]:.9g}")
            lines.append(" outer loop")
            lines.extend(f"  vertex {p[0]:.9g} {p[1]:.9g} {p[2]:.9g}" for p in tri)
            lines.append(" endloop")
            lines.append("endfacet")
        lines.append("endsolid cadforai")
        data = ("\n".join(lines) + "\n").encode("ascii")
    atomic_write_bytes(Path(path), data)
    return len(data)
