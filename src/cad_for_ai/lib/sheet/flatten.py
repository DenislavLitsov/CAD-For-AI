"""Flat patterns of sheet-metal models (section 8.4): build123d unfold(shell, SheetMetalParameters) develops the
reference shell into its blank on Plane.XY (lower-left corner at the origin); the blank's outline becomes the CUT
layer of a FlatModel and each bend's centre line a BEND_UP or BEND_DOWN line, with one bend-table row per bend.

Bend table (per bend face of the sheet): ref (its name), angle_deg, radius_mm (inside radius), allowance_mm
BA = angle (rad) x (r + K t) (the neutral arc length), deduction_mm BD = 2 (r + t) tan(angle / 2) - BA (two outside
setbacks minus the allowance; null from 180 deg on, hems and curls, whose outside setback is undefined), up (the
bend folds toward +z of the blank as it lies). OCP and build123d are imported inside the functions.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.lib.part import failures

if TYPE_CHECKING:
    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.flat import FlatModel

__all__ = ["BendRow", "allowance", "deduction", "unfold"]

_JOIN = 1e-6
MAX_DEDUCTION_ANGLE_DEG = 180.0 - 1e-6  # bends from here on (hems, curls) have no bend deduction


def allowance(angle_deg: float, radius: float, thickness: float, k: float) -> float:
    """Bend allowance BA = angle (rad) x (r + K t): the neutral fibre's arc length."""
    return math.radians(abs(angle_deg)) * (radius + k * thickness)


def deduction(angle_deg: float, radius: float, thickness: float, k: float) -> float | None:
    """Bend deduction BD = 2 (r + t) tan(angle / 2) - BA: the two outside setbacks minus the allowance; None from
    180 deg on (a hem or curl has no outside virtual sharp, so no setback)."""
    if abs(angle_deg) >= MAX_DEDUCTION_ANGLE_DEG:
        return None
    return 2.0 * (radius + thickness) * math.tan(math.radians(abs(angle_deg)) / 2.0) - allowance(
        angle_deg, radius, thickness, k
    )


BendRow = tuple[str, float, float, float, float, bool]


def unfold(model: BrepModel) -> tuple[FlatModel, dict[str, Any]]:
    """The flat pattern of a sheet model: (FlatModel with CUT, BEND_UP and BEND_DOWN, data) where data holds
    flat_size_mm [x, y], area_mm2 and bends (table ref angle_deg radius_mm allowance_mm deduction_mm up)."""
    import build123d as bd

    from cad_for_ai.kernel.flat import FlatModel
    from cad_for_ai.kernel.sheet import b3d_params
    from cad_for_ai.lib.sheet.ops import _shell

    params = model.sheet
    assert params is not None
    shell = _shell(model)
    with failures.kernel_errors(
        "unfolding the sheet", "check that the sheet is developable (planar faces and cylindrical bends only)"
    ):
        out = bd.unfold(shell, b3d_params(params), align=bd.Align.MIN)
    flat, face_map = out.flat, out.face_map
    topo = model._topo()
    rows: list[list[Any]] = []
    up: list[dict[str, Any]] = []
    down: list[dict[str, Any]] = []
    t, k = params.thickness_mm, params.k_factor
    records = []
    for f in flat.faces():
        rec = face_map.get(f)
        if rec is None or not rec.is_bend:
            continue
        fid = topo.face_id(rec.sheet_face.wrapped)
        ref = model.names.name(fid) if fid >= 0 else None
        records.append((ref or (f"face:{fid}" if fid >= 0 else "bend"), rec))
    records.sort(key=lambda r: r[0].encode("utf-8"))
    for ref, rec in records:
        ang, r = float(rec.angle), float(rec.inside_radius)
        rows.append([ref, abs(ang), r, allowance(ang, r, t, k), deduction(ang, r, t, k), bool(rec.up)])
        if rec.bend_line is not None:
            p0, p1 = rec.bend_line.position_at(0), rec.bend_line.position_at(1)
            line = {"type": "line", "p0": [_r(p0.X), _r(p0.Y)], "p1": [_r(p1.X), _r(p1.Y)], "ref": ref}
            (up if rec.up else down).append(line)
    outline = _outline(flat)
    (x0, y0), (x1, y1) = _extent(outline)
    shift = np.array([x0, y0])
    cut = [_shifted(e, shift) for e in outline]
    layers = {
        "CUT": _numbered(cut),
        "BEND_UP": _numbered([_shifted(e, shift) for e in up]),
        "BEND_DOWN": _numbered([_shifted(e, shift) for e in down]),
    }
    flat_model = FlatModel(layers=layers, meta={"source": "sheet.unfold", "thickness_mm": t})
    data = {
        "flat_size_mm": [float(x1 - x0), float(y1 - y0)],
        "area_mm2": float(flat.area),
        "bends": {
            "cols": ["ref", "angle_deg", "radius_mm", "allowance_mm", "deduction_mm", "up"],
            "rows": rows,
        },
    }
    return flat_model, data


def _r(v: float) -> float:
    x = round(float(v), 9)
    return 0.0 if x == 0 else x


def _extent(ents: Sequence[dict[str, Any]]) -> tuple[tuple[float, float], tuple[float, float]]:
    """(min, max) corners of flat entities: line ends, circle boxes, arc ends plus the quadrant points inside the
    arc, polyline points."""
    pts: list[tuple[float, float]] = []
    for e in ents:
        if e["type"] == "line":
            pts += [tuple(e["p0"]), tuple(e["p1"])]
        elif e["type"] == "circle":
            (cx, cy), r = e["c"], e["r"]
            pts += [(cx - r, cy - r), (cx + r, cy + r)]
        elif e["type"] == "arc":
            (cx, cy), r = e["c"], e["r"]
            a0, a1 = float(e["a0_deg"]), float(e["a1_deg"])
            span = (a1 - a0) % 360.0 or 360.0
            quadrants = [q for q in (0.0, 90.0, 180.0, 270.0) if (q - a0) % 360.0 <= span]
            for a in [a0, a0 + span, *quadrants]:
                pts.append((cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a))))
        else:
            pts += [tuple(p) for p in e["pts"]]
    arr = np.asarray(pts, dtype=float)
    lo, hi = arr.min(axis=0), arr.max(axis=0)
    return (float(lo[0]), float(lo[1])), (float(hi[0]), float(hi[1]))


def _shifted(ent: dict[str, Any], shift: np.ndarray) -> dict[str, Any]:
    """An entity moved by -shift (the blank's lower-left corner to the origin)."""
    out = dict(ent)
    for key in ("p0", "p1", "c"):
        if key in out:
            out[key] = [_r(out[key][0] - shift[0]), _r(out[key][1] - shift[1])]
    if "pts" in out:
        out["pts"] = [[_r(x - shift[0]), _r(y - shift[1])] for x, y in out["pts"]]
    return out


def _numbered(ents: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"id": f"e{i}", **e} for i, e in enumerate(ents)]


def _outline(flat: Any) -> list[dict[str, Any]]:
    """The blank's free edges as flat entities: lines (collinear neighbours merged), arcs, circles, and polylines
    for other curves."""
    from cad_for_ai.kernel.brep import _edge_polyline, _Topo

    topo = _Topo(flat.wrapped)
    ents: list[dict[str, Any]] = []
    for i, fids in enumerate(topo.edge_faces):
        if len(fids) != 1:
            continue
        e = topo.edges[i]
        ents.append(_entity(e, _edge_polyline(e)))
    return _merge_lines(ents)


def _entity(edge: Any, pts: np.ndarray) -> dict[str, Any]:
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line

    ad = BRepAdaptor_Curve(edge)
    kind = ad.GetType()
    p2 = pts[:, :2]
    if kind == GeomAbs_Line or _straight(p2):
        return {"type": "line", "p0": [_r(p2[0][0]), _r(p2[0][1])], "p1": [_r(p2[-1][0]), _r(p2[-1][1])]}
    if kind == GeomAbs_Circle:
        circ = ad.Circle()
        c = circ.Location()
        r = float(circ.Radius())
        if bool(ad.IsClosed()):
            return {"type": "circle", "c": [_r(c.X()), _r(c.Y())], "r": r}
        a0 = math.degrees(math.atan2(p2[0][1] - c.Y(), p2[0][0] - c.X()))
        a1 = math.degrees(math.atan2(p2[-1][1] - c.Y(), p2[-1][0] - c.X()))
        mid = p2[len(p2) // 2]
        am = math.degrees(math.atan2(mid[1] - c.Y(), mid[0] - c.X()))
        if (am - a0) % 360.0 > (a1 - a0) % 360.0:  # the arc runs clockwise: store it counter-clockwise
            a0, a1 = a1, a0
        return {"type": "arc", "c": [_r(c.X()), _r(c.Y())], "r": r, "a0_deg": a0 % 360.0, "a1_deg": a1 % 360.0}
    return {"type": "polyline", "pts": [[_r(x), _r(y)] for x, y in p2], "closed": False}


def _straight(p: np.ndarray, tol: float = 1e-7) -> bool:
    if len(p) < 2:
        return False
    a, b = p[0], p[-1]
    d = b - a
    n = float(np.linalg.norm(d))
    if n < tol:
        return False
    v = p - a
    dev = np.abs(v[:, 0] * d[1] - v[:, 1] * d[0]) / n
    return bool(dev.max() <= max(tol, 1e-9 * n))


def _merge_lines(ents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge line entities that share an end point and are collinear (one cut instead of three)."""
    lines = [e for e in ents if e["type"] == "line"]
    other = [e for e in ents if e["type"] != "line"]
    changed = True
    while changed:
        changed = False
        for i in range(len(lines)):
            for j in range(i + 1, len(lines)):
                m = _join(lines[i], lines[j])
                if m is not None:
                    lines[i] = m
                    del lines[j]
                    changed = True
                    break
            if changed:
                break
    return lines + other


def _join(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any] | None:
    pa = [np.asarray(a["p0"], float), np.asarray(a["p1"], float)]
    pb = [np.asarray(b["p0"], float), np.asarray(b["p1"], float)]
    for i in (0, 1):
        for j in (0, 1):
            if np.linalg.norm(pa[i] - pb[j]) <= _JOIN:
                u = pa[1 - i] - pa[i]
                v = pb[1 - j] - pb[j]
                nu, nv = float(np.linalg.norm(u)), float(np.linalg.norm(v))
                if nu < _JOIN or nv < _JOIN:
                    return None
                cross = abs(float(u[0] * v[1] - u[1] * v[0])) / (nu * nv)
                if cross < 1e-9 and float(u @ v) < 0:  # collinear and on opposite sides of the shared point
                    return {
                        "type": "line",
                        "p0": [_r(pa[1 - i][0]), _r(pa[1 - i][1])],
                        "p1": [_r(pb[1 - j][0]), _r(pb[1 - j][1])],
                    }
    return None
