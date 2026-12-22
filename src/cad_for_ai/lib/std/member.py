"""Structural stock swept through square-cut ends and bisected miter planes."""

from __future__ import annotations

import math
import re

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Result
from cad_for_ai.kernel.brep import BrepModel
from cad_for_ai.lib.std.stock import _parse


def _profile(ctx, profile):
    import build123d as bd

    spec = re.sub(r"\s+", "", profile.lower()).replace("×", "x")
    if spec.startswith(("square_tube_", "rect_tube_")):
        values = spec.split("_")[-1].split("x")
        if len(values) == 2 and spec.startswith("square"):
            values.insert(0, values[0])
        if len(values) != 3 or (spec.startswith("square") and values[0] != values[1]):
            raise CadError("E_PARAM_RANGE", "invalid rectangular tube", "use square_tube_20x20x2 or rect_tube_30x20x2")
        spec = "box" + "x".join(values)
    elif spec.startswith("round_tube_"):
        spec = "tube" + spec.removeprefix("round_tube_")
    shape, d = _parse(spec)
    props = ctx.call("calc.section", shape=shape, dims={k + "_mm": v for k, v in d.items()}).data
    area = props["area_mm2"]
    if shape in ("circle", "tube"):
        diameter = d.get("od", d.get("d"))
        ring = bd.Circle(diameter / 2)
        if shape == "tube":
            ring -= bd.Circle(diameter / 2 - d["t"])
    elif shape in ("rect", "rect_tube"):
        ring = bd.Rectangle(d["b"], d["h"])
        if shape == "rect_tube":
            ring -= bd.Rectangle(d["b"] - 2 * d["t"], d["h"] - 2 * d["t"])
    else:
        w, h, tw, tf = d["b"], d["h"], d["tw"], d["tf"]
        cx, cy = props["centroid_mm"]
        web = w / 2 if shape == "i" else tw / 2
        ring = bd.Pos(w / 2 - cx, tf / 2 - cy) * bd.Rectangle(w, tf)
        ring += bd.Pos(web - cx, h / 2 - cy) * bd.Rectangle(tw, h)
        if shape != "angle":
            ring += bd.Pos(w / 2 - cx, h - tf / 2 - cy) * bd.Rectangle(w, tf)
    if not math.isclose(ring.area, area, rel_tol=1e-8):
        raise CadError("E_GEOM_OP_FAILED", "section area differs from the analytic profile", "check profile dimensions")
    return ring, float(area)


def member(ctx: Ctx, path: list, profile: str, material: str, roll: float) -> Result:
    import build123d as bd

    if not 2 <= len(path) <= 512:
        raise CadError("E_PARAM_RANGE", "invalid path size", "provide 2 to 512 points", param="path_mm")
    stock = ctx.profile(material)
    density = stock.get("density_g_cm3")
    if stock.kind != "material" or type(density) not in (int, float) or not 0 < density < math.inf:
        raise CadError(
            "E_PROFILE_INVALID",
            "a material density is required",
            "select a material profile with density_g_cm3",
            param="material",
        )
    points = np.array(path, dtype=float)
    vec = np.diff(points, axis=0)
    lengths = np.linalg.norm(vec, axis=1)
    if np.min(lengths) < 1e-6 or np.max(abs(points)) > 1.0e9:
        raise CadError("E_PARAM_RANGE", "invalid member segment", "remove repeated points and check dimensions")
    unit = vec / lengths[:, None]
    turns = np.degrees(np.arccos(np.clip(np.sum(unit[1:] * unit[:-1], axis=1), -1, 1)))
    if np.any(turns > 179.99) or np.linalg.norm(points[0] - points[-1]) < 1e-6:
        raise CadError(
            "E_PARAM_CONFLICT", "closed or reversing member axis", "build separate open members without a reversal"
        )
    angles = [0.0, *(turns / 2).tolist(), 0.0]
    cuts = []
    for i, span in enumerate(lengths):
        cuts.append([i, float(span), angles[i], angles[i + 1]])
    ring, area = _profile(ctx, profile)
    direction = unit[0]
    # Keep section Y vertical where possible. Roll is a rotation about the
    # positive path tangent at the start of the sweep.
    up = np.array([0.0, 0.0, 1.0]) if abs(direction[2]) < 0.99999 else np.array([0.0, 1.0, 0.0])
    right = np.cross(up, direction)
    right /= np.linalg.norm(right)
    right = math.cos(math.radians(roll)) * right + math.sin(math.radians(roll)) * np.cross(direction, right)
    start = bd.Plane(origin=tuple(points[0]), x_dir=tuple(right), z_dir=tuple(direction))
    bare = points[np.r_[True, turns > 1e-7, True]]
    fix = "lengthen the segments or use a smaller section to avoid intersecting miters"
    try:
        wire = bd.Wire.make_polygon([tuple(p) for p in bare], close=False)
        body = bd.sweep(start * ring, path=wire, transition=bd.Transition.RIGHT)
        actual = float(body.volume)
        length = float(lengths.sum())
        if not body.is_valid or len(body.solids()) != 1 or not math.isclose(actual, area * length, rel_tol=1e-7):
            raise CadError("E_GEOM_OP_FAILED", "member failed a volume or continuity check", fix)

        def role(i, raw, origin):
            face = bd.Face(raw)
            if face.geom_type == bd.GeomType.PLANE and math.isclose(face.area, area, rel_tol=1e-7):
                center = np.asarray(tuple(face.center(bd.CenterOf.MASS)))
                if np.linalg.norm(center - points[0]) < 1e-5:
                    return "start", None
                if np.linalg.norm(center - points[-1]) < 1e-5:
                    return "end", None
            return "side", None

        out = BrepModel.from_shape(body, feature=ctx.feature, roles=role)
    except CadError:
        raise
    except Exception as err:
        raise CadError("E_GEOM_OP_FAILED", "unable to sweep this profile", fix) from err
    out = out.evolve(meta={"spec": profile, "material": material})
    return Result(
        models={"out": out},
        data={
            "length_mm": length,
            "mass_g": actual * density / 1000,
            "area_mm2": area,
            "volume_mm3": actual,
            "cut_angles_deg": [angle for row in cuts for angle in row[2:]],
            "cuts": {"cols": ["segment", "length_mm", "start_deg", "end_deg"], "rows": cuts},
        },
        method="exact_brep",
        accuracy={"rel": 1e-7},
    )
