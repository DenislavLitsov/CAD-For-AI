"""Section properties in centroidal x (horizontal) and y (vertical) axes, dimensions in mm."""

from __future__ import annotations

import math
from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.calc.common import positive, require

# Wall thickness is measured normal to the surface. The two legs of an angle
# use the same thickness unless web and flange are specified separately.
_SHAPES = {
    "rect": ("b", "h"),
    "circle": ("d",),
    "tube": ("od", "id"),
    "rect_tube": ("b", "h", "t"),
    "i": ("b", "h", "tw", "tf"),
    "channel": ("b", "h", "tw", "tf"),
    "angle": ("b", "h", "tw", "tf"),
}
_NAMES = {
    "width": "b",
    "height": "h",
    "diameter": "d",
    "thickness": "t",
    "outer_d": "od",
    "inner_d": "id",
    "web": "tw",
    "flange": "tf",
}


def dimensions(ctx: Ctx, shape: str, dims: dict, path: str = "dims") -> dict[str, float]:
    if not isinstance(shape, str) or shape not in _SHAPES:
        raise CadError(
            "E_PARAM_RANGE",
            "unknown cross-section",
            "use a shape from calc.section",
            param="shape",
            allowed=list(_SHAPES),
        )
    if not isinstance(dims, dict):
        raise CadError(
            "E_PARAM_TYPE", f"{path} must be an object", "supply dimensions such as b_mm and h_mm", param=path
        )
    fields = _SHAPES[shape]
    allowed = list(fields)
    if shape in ("tube", "angle", "i", "channel"):
        allowed.append("t")
    values: dict[str, float] = {}
    for key, raw in dims.items():
        name = key.removesuffix("_mm")
        name = _NAMES.get(name, name)
        if shape == "tube" and name == "d":
            name = "od"
        if name not in allowed:
            raise CadError(
                "E_PARAM_UNKNOWN",
                f"unknown {shape} dimension {key!r}",
                "use one of the listed dimensions",
                param=f"{path}.{key}",
                allowed=[s + "_mm" for s in allowed],
            )
        if name in values:
            raise CadError("E_PARAM_CONFLICT", f"duplicate dimension {name}_mm", "pass each dimension once", param=path)
        full = f"{path}.{key}"
        values[name] = positive(full, ctx.convert(raw, "mm", full))
    if "t" in values and "t" not in fields:
        if "id" in values or "tw" in values or "tf" in values:
            raise CadError(
                "E_PARAM_CONFLICT",
                "t_mm conflicts with id_mm or tw_mm/tf_mm",
                "specify a uniform wall or individual dimensions",
                param=path,
            )
        t = values.pop("t")
        if shape == "tube":
            values["id"] = positive(f"{path}.od_mm", values.get("od")) - 2 * t
        else:
            values.update(tw=t, tf=t)
    for name in fields:
        positive(f"{path}.{name}_mm", values.get(name))
    if shape == "tube":
        require(values["id"] < values["od"], path, "such that 0 < id_mm < od_mm")
    elif shape == "rect_tube":
        require(2 * values["t"] < min(values["b"], values["h"]), path, "such that 2*t_mm < min(b_mm,h_mm)")
    elif shape in ("angle", "channel", "i"):
        legs = 1 if shape == "angle" else 2
        require(
            values["tw"] < values["b"] and legs * values["tf"] < values["h"],
            path,
            f"such that tw_mm < b_mm and {legs}*tf_mm < h_mm",
        )
    return values


def properties(shape: str, dims: dict[str, float]) -> dict[str, Any]:
    """The origin is the lower left of the outer bounding rectangle."""
    if shape in ("circle", "tube"):
        d, inner = (dims["d"], 0) if shape == "circle" else (dims["od"], dims["id"])
        area = math.pi * (d - inner) * (d + inner) / 4
        ix = iy = area * (d * d + inner * inner) / 16
        cx = cy = d / 2
        b = h = d
    else:
        b, h = dims["b"], dims["h"]
        # Positive rectangles only, to preserve precision on thin walls.
        if shape == "rect":
            plates = [(b, h, b / 2, h / 2)]
        else:
            tw, tf = (dims["t"], dims["t"]) if shape == "rect_tube" else (dims["tw"], dims["tf"])
            height = h - (tf if shape == "angle" else 2 * tf)
            plates = [(b, tf, b / 2, tf / 2), (tw, height, b / 2 if shape == "i" else tw / 2, tf + height / 2)]
            if shape != "angle":
                plates.append((b, tf, b / 2, h - tf / 2))
            if shape == "rect_tube":
                plates.append((tw, height, b - tw / 2, h / 2))
        area = sum(w * t for w, t, x, y in plates)
        cx = sum(w * t * x for w, t, x, y in plates) / area
        cy = sum(w * t * y for w, t, x, y in plates) / area
        ix = sum(w * t * (t * t / 12 + (y - cy) ** 2) for w, t, x, y in plates)
        iy = sum(w * t * (w * w / 12 + (x - cx) ** 2) for w, t, x, y in plates)
    return {
        "area_mm2": area,
        "ixx_mm4": ix,
        "iyy_mm4": iy,
        "j_mm4": ix + iy,
        "zx_mm3": ix / max(cy, h - cy),
        "zy_mm3": iy / max(cx, b - cx),
        "centroid_mm": [cx, cy],
    }


def rectangle_torsion(b: float, h: float) -> tuple[float, float]:
    """Saint-Venant rectangular bar series. Return (torsion constant, torsional section modulus)."""
    short, long = sorted((b, h))
    beta = math.pi * long / (2 * short)
    # Omitted odd terms have a sum below 4e-11. Use exp(-x) to avoid cosh overflow.
    series = sum(math.tanh(n * beta) / n**5 for n in range(1, 257, 2))
    j = long * short**3 / 3 * (1 - 192 / math.pi**5 * (short / long) * series)
    shear = 0.0
    for n in range(1, 23, 2):
        e = math.exp(-n * beta)
        shear += 2 * e / ((1 + e * e) * n * n)
    return j, j / (short * (1 - 8 / math.pi**2 * shear))
